"""Integration tests for GDT 1450/QD-TCT XML, zxing QR fast-paths, HEIC/PDF/stream prep."""

import io
from collections.abc import AsyncIterator
from decimal import Decimal
from pathlib import Path

import pillow_heif
import pypdfium2
import pytest
import zxingcpp
from PIL import Image

from receiptflow.adapters.outbound.deterministic.gdt_xml_parser import GdtXml1450ParserAdapter
from receiptflow.adapters.outbound.deterministic.zxing_qr_decoder import ZxingReceiptQrAdapter
from receiptflow.adapters.outbound.storage.local_receipt_storage import LocalReceiptStorageAdapter
from receiptflow.adapters.outbound.storage.media_preprocessor import read_bounded_upload_chunks
from receiptflow.domain.enums import SubmissionSourceKind
from receiptflow.domain.exceptions import ValidationDomainError

pillow_heif.register_heif_opener()

SAMPLE_GDT_1450_XML = """<?xml version="1.0" encoding="UTF-8"?>
<HDon>
  <DLHDon Id="data">
    <TTChung>
      <PBan>2.0.1</PBan>
      <KHMSHDon>1</KHMSHDon>
      <KHHDon>C26TAA</KHHDon>
      <SHDon>0004582</SHDon>
      <NLap>2026-12-20</NLap>
      <DVTTe>VND</DVTTe>
      <TGia>1</TGia>
    </TTChung>
    <NDHDon>
      <NBan>
        <Ten>CÔNG TY CỔ PHẦN THƯƠNG MẠI MINH AN</Ten>
        <MST>0101234567</MST>
        <DChi>Số 18 Cầu Giấy, Phường Quan Hoa, Hà Nội</DChi>
      </NBan>
      <TToan>
        <TgTCThue>1000000</TgTCThue>
        <TgTThue>100000</TgTThue>
        <TgTTTBSo>1100000</TgTTTBSo>
      </TToan>
    </NDHDon>
  </DLHDon>
  <MCCQT>M1-26-ABCDE-00045829991</MCCQT>
  <DSCKS><NBan><Signature>valid-sig</Signature></NBan></DSCKS>
</HDon>
""".encode()

MALICIOUS_XXE_XML = b"""<?xml version="1.0"?>
<!DOCTYPE foo [<!ELEMENT foo ANY ><!ENTITY xxe SYSTEM "file:///etc/passwd" >]>
<HDon><DLHDon><NDHDon><NBan><Ten>&xxe;</Ten></NBan></NDHDon></DLHDon></HDon>
"""


def test_gdt_1450_xml_parser_extracts_deterministic_fields_and_blocks_xxe() -> None:
    parser = GdtXml1450ParserAdapter()
    out = parser.try_parse_xml(SAMPLE_GDT_1450_XML)
    assert out is not None
    assert out.pipeline_code == "FAST_XML_1450"
    assert out.estimated_cost_usd == 0.0
    assert out.raw_extraction.seller_raw == "CÔNG TY CỔ PHẦN THƯƠNG MẠI MINH AN"
    assert out.raw_extraction.seller_tax_id_raw == "0101234567"
    assert out.raw_extraction.invoice_number_raw == "1C26TAA-0004582"
    assert out.raw_extraction.tax_authority_code_raw == "M1-26-ABCDE-00045829991"
    assert out.raw_extraction.timestamp_raw == "2026-12-20"
    assert out.raw_extraction.total_cost_raw == "1100000"
    assert out.raw_extraction.subtotal_amount_raw == Decimal("1000000")
    assert out.raw_extraction.tax_amount_raw == Decimal("100000")
    assert len(out.build_evidence_map()["total_cost"]) == 1

    with pytest.raises(ValidationDomainError, match="Unsafe XML"):
        parser.try_parse_xml(MALICIOUS_XXE_XML)


def test_zxing_qr_decoder_parses_structured_einvoice_qr_and_skips_generic_urls() -> None:
    decoder = ZxingReceiptQrAdapter()

    payload = (
        '{"seller":"HIGHLANDS COFFEE","mst":"0312899111","invoice_no":"K26HLC-8891",'
        '"date":"2026-12-20T09:15:00","total":"145000","currency":"VND"}'
    )
    bc = zxingcpp.create_barcode(payload, zxingcpp.BarcodeFormat.QRCode)
    qr_img = Image.fromarray(zxingcpp.write_barcode_to_image(bc, scale=5)).convert("RGB")
    buf = io.BytesIO()
    qr_img.save(buf, format="PNG")

    out = decoder.try_parse_qr_image(buf.getvalue())
    assert out is not None
    assert out.pipeline_code == "FAST_QR"
    assert out.estimated_cost_usd == 0.0
    assert out.raw_extraction.seller_raw == "HIGHLANDS COFFEE"
    assert out.raw_extraction.seller_tax_id_raw == "0312899111"
    assert out.raw_extraction.total_cost_raw == "145000"

    # Generic marketing URL QR must return None so standard OCR/VLM pipeline runs
    url_bc = zxingcpp.create_barcode("https://example.com/promo", zxingcpp.BarcodeFormat.QRCode)
    url_img = Image.fromarray(zxingcpp.write_barcode_to_image(url_bc, scale=4)).convert("RGB")
    url_buf = io.BytesIO()
    url_img.save(url_buf, format="PNG")
    assert decoder.try_parse_qr_image(url_buf.getvalue()) is None


@pytest.mark.asyncio
async def test_storage_ingests_heic_multipage_pdf_xml_multishot_and_guards_oom_stream(
    tmp_path: Path,
) -> None:
    storage = LocalReceiptStorageAdapter(
        root_dir=tmp_path / "receipts",
        max_image_side_px=1200,
        max_upload_bytes=1_048_576,
        allowed_mime_types=(
            "image/jpeg",
            "image/png",
            "image/webp",
            "image/heic",
            "image/heif",
            "application/pdf",
            "application/xml",
            "text/xml",
        ),
    )

    # 1. Real iPhone HEIC upload
    base_img = Image.new("RGB", (900, 1800), color=(248, 248, 245))
    heic_buf = io.BytesIO()
    base_img.save(heic_buf, format="HEIF", quality=85)
    stored_heic = storage.store_receipt(
        heic_buf.getvalue(), "image/heic", case_code="EXP-HEIC", version_number=1
    )
    assert stored_heic.mime_type == "image/jpeg"
    assert stored_heic.source_kind == SubmissionSourceKind.IMAGE
    assert len(stored_heic.image_dhash) == 16

    # 2. Real 2-page PDF receipt stitched vertically
    pdf = pypdfium2.PdfDocument.new()
    pdf.new_page(300, 400)
    pdf.new_page(300, 400)
    pdf_buf = io.BytesIO()
    pdf.save(pdf_buf)
    stored_pdf = storage.store_receipt(
        pdf_buf.getvalue(), "application/pdf", case_code="EXP-PDF", version_number=1
    )
    assert stored_pdf.source_kind == SubmissionSourceKind.PDF
    assert stored_pdf.page_count == 2
    assert stored_pdf.mime_type == "image/jpeg"

    # 3. E-invoice XML stored losslessly
    stored_xml = storage.store_receipt(
        SAMPLE_GDT_1450_XML, "application/xml", case_code="EXP-XML", version_number=1
    )
    assert stored_xml.source_kind == SubmissionSourceKind.EINVOICE_XML
    assert stored_xml.mime_type == "application/xml"

    # 4. Multi-shot long receipt stitching (2 JPEG frames -> 1 tall JPEG)
    jpg_a, jpg_b = io.BytesIO(), io.BytesIO()
    Image.new("RGB", (600, 900), color=(250, 240, 240)).save(jpg_a, format="JPEG")
    Image.new("RGB", (600, 900), color=(240, 250, 240)).save(jpg_b, format="JPEG")
    stored_multi = storage.store_multi_shot_receipt(
        (jpg_a.getvalue(), jpg_b.getvalue()),
        case_code="EXP-MULTI",
        version_number=1,
    )
    assert stored_multi.source_kind == SubmissionSourceKind.MULTI_IMAGE
    assert stored_multi.page_count == 2

    # 5. Streaming chunked OOM guard aborts immediately when cumulative chunks exceed cap
    chunks_read = 0

    async def _oversized_stream() -> AsyncIterator[bytes]:
        nonlocal chunks_read
        for _ in range(10):
            chunks_read += 1
            yield b"x" * 65536

    with pytest.raises(ValidationDomainError, match="exceeds limit"):
        await read_bounded_upload_chunks(_oversized_stream(), max_bytes=150_000)
    assert chunks_read == 3
