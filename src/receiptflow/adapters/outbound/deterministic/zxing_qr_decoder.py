"""Fast local QR code receipt decoder powered by zxing-cpp."""

import io
import json
import time

import zxingcpp
from PIL import Image

from receiptflow.adapters.outbound.deterministic.gdt_xml_parser import GdtXml1450ParserAdapter
from receiptflow.domain.value_objects import (
    BoundingBox,
    OcrTextLine,
    PipelineExecutionOutput,
    RawStructuredExtraction,
    SpatialReceiptLine,
)


class CompositeDeterministicParserAdapter:
    """Combines GDT 1450 XML parsing with zxing-cpp QR fast-path extraction."""

    def __init__(self) -> None:
        self._xml = GdtXml1450ParserAdapter()
        self._qr = ZxingReceiptQrAdapter()

    def try_parse_xml(self, raw_bytes: bytes) -> PipelineExecutionOutput | None:
        """Attempt GDT 1450 XML parsing."""
        return self._xml.try_parse_xml(raw_bytes)

    def try_parse_qr_image(self, image_bytes: bytes) -> PipelineExecutionOutput | None:
        """Attempt structured QR decoding on normalized receipt image."""
        return self._qr.try_parse_qr_image(image_bytes)


class ZxingReceiptQrAdapter:
    """Decodes structured JSON or pipe-delimited e-invoice QR codes on receipt images."""

    def try_parse_qr_image(self, image_bytes: bytes) -> PipelineExecutionOutput | None:
        """Scan receipt image for structured e-invoice QR returning output when matched."""
        t0 = time.perf_counter()
        try:
            with Image.open(io.BytesIO(image_bytes)) as opened:
                gray = opened.convert("L")
                barcodes = zxingcpp.read_barcodes(gray)
        except Exception:
            return None

        for code in barcodes:
            raw_text = str(getattr(code, "text", "") or "").strip()
            if not raw_text:
                continue
            parsed = self._parse_qr_payload(raw_text)
            if parsed is not None:
                elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 3)
                return self._build_output(parsed, elapsed_ms)
        return None

    @staticmethod
    def _parse_qr_payload(text: str) -> RawStructuredExtraction | None:
        if text.startswith("{") and text.endswith("}"):
            try:
                obj = json.loads(text)
            except ValueError:
                return None
            if not isinstance(obj, dict):
                return None
            seller = obj.get("seller") or obj.get("company") or obj.get("ten_nban")
            total = obj.get("total") or obj.get("total_cost") or obj.get("amount")
            mst = obj.get("mst") or obj.get("tax_id")
            if total is None or (not seller and not mst):
                return None
            return RawStructuredExtraction(
                seller_raw=str(seller) if seller else (f"MST {mst}" if mst else None),
                seller_address_raw=str(obj["address"]) if obj.get("address") else None,
                timestamp_raw=str(obj.get("date") or obj.get("timestamp") or "") or None,
                total_cost_raw=str(total),
                currency_raw=str(obj.get("currency") or "VND"),
                seller_line_ids=("L01",),
                timestamp_line_ids=("L02",),
                total_cost_line_ids=("L03",),
                seller_tax_id_raw=str(mst) if mst else None,
                invoice_number_raw=str(obj["invoice_no"]) if obj.get("invoice_no") else None,
                tax_authority_code_raw=str(obj["mccqt"]) if obj.get("mccqt") else None,
            )

        # Pipe-delimited POS e-invoice QR: MST|SERIAL|INVOICE_NO|DATE|TOTAL|MCCQT[|SELLER]
        if "|" in text:
            parts = [p.strip() for p in text.split("|")]
            if len(parts) >= 5 and parts[0].isdigit() and any(ch.isdigit() for ch in parts[4]):
                mst, serial, inv_no, dt_val, total_val = parts[:5]
                mccqt = parts[5] if len(parts) >= 6 and parts[5] else None
                seller = parts[6] if len(parts) >= 7 and parts[6] else f"MST {mst}"
                return RawStructuredExtraction(
                    seller_raw=seller,
                    seller_address_raw=None,
                    timestamp_raw=dt_val or None,
                    total_cost_raw=total_val,
                    currency_raw="VND",
                    seller_line_ids=("L01",),
                    timestamp_line_ids=("L02",),
                    total_cost_line_ids=("L03",),
                    seller_tax_id_raw=mst,
                    invoice_number_raw=f"{serial}-{inv_no}" if serial else inv_no,
                    tax_authority_code_raw=mccqt,
                )
        return None

    @staticmethod
    def _build_output(
        raw_ext: RawStructuredExtraction, elapsed_ms: float
    ) -> PipelineExecutionOutput:
        rows = [
            ("L01", f"Seller: {raw_ext.seller_raw or ''} (MST: {raw_ext.seller_tax_id_raw or ''})"),
            ("L02", f"Date: {raw_ext.timestamp_raw or ''}"),
            ("L03", f"Total: {raw_ext.total_cost_raw or ''} {raw_ext.currency_raw or 'VND'}"),
        ]
        ocr_lines = tuple(
            OcrTextLine(text=t, bbox=BoundingBox(10, i * 26, 400, i * 26 + 20))
            for i, (_, t) in enumerate(rows, start=1)
        )
        spatial_lines = tuple(
            SpatialReceiptLine(line_id=lid, text=t, bbox=BoundingBox(10, i * 26, 400, i * 26 + 20))
            for i, (lid, t) in enumerate(rows, start=1)
        )
        return PipelineExecutionOutput(
            pipeline_code="FAST_QR",
            ocr_model_version="zxing-cpp-qr",
            llm_model_version="deterministic-qr",
            ocr_lines=ocr_lines,
            spatial_lines=spatial_lines,
            spatial_text="\n".join(f"[{lid}] {t}" for lid, t in rows),
            raw_extraction=raw_ext,
            ocr_latency_ms=elapsed_ms,
            llm_latency_ms=0.0,
            total_latency_ms=elapsed_ms,
            estimated_cost_usd=0.0,
        )
