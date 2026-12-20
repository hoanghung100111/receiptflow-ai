"""Vietnam GDT 1450/QD-TCT electronic invoice XML parser hardened against XXE."""

import time
from decimal import Decimal, InvalidOperation
from typing import Any
from xml.etree.ElementTree import Element

from defusedxml import ElementTree as SafeET
from defusedxml.common import DefusedXmlException

from receiptflow.domain.exceptions import ValidationDomainError
from receiptflow.domain.value_objects import (
    BoundingBox,
    OcrTextLine,
    PipelineExecutionOutput,
    RawStructuredExtraction,
    SpatialReceiptLine,
)


def _local_tag(tag: str) -> str:
    return tag.rsplit("}", maxsplit=1)[-1] if "}" in tag else tag


def _find_child_text(parent: Element | None, *path: str) -> str | None:
    node = parent
    for target in path:
        if node is None:
            return None
        matched: Element | None = None
        for child in list(node):
            if _local_tag(child.tag) == target:
                matched = child
                break
        node = matched
    if node is None or node.text is None:
        return None
    stripped = node.text.strip()
    return stripped if stripped else None


def _parse_dec(raw: str | None) -> Decimal | None:
    if raw is None:
        return None
    try:
        return Decimal(raw.replace(",", "").strip())
    except InvalidOperation:
        return None


class GdtXml1450ParserAdapter:
    """Extracts 100%-accurate invoice fields from Vietnam GDT 1450/QD-TCT XML payloads."""

    def try_parse_xml(self, raw_bytes: bytes) -> PipelineExecutionOutput | None:
        """Parse XML bytes returning deterministic PipelineExecutionOutput when schema matches."""
        t0 = time.perf_counter()
        trimmed = raw_bytes.lstrip(b"\xef\xbb\xbf \t\r\n")
        if not trimmed.startswith(b"<"):
            return None

        try:
            root: Any = SafeET.fromstring(raw_bytes)
        except DefusedXmlException as exc:
            raise ValidationDomainError(f"Unsafe XML entity or DTD blocked: {exc}") from exc
        except Exception as exc:
            raise ValidationDomainError(f"Malformed e-invoice XML stream: {exc}") from exc

        dl_node: Element | None = root if _local_tag(root.tag) == "DLHDon" else None
        if dl_node is None:
            for elem in root.iter():
                if _local_tag(elem.tag) == "DLHDon":
                    dl_node = elem
                    break
        if dl_node is None:
            return None

        seller = _find_child_text(dl_node, "NDHDon", "NBan", "Ten")
        mst = _find_child_text(dl_node, "NDHDon", "NBan", "MST")
        addr = _find_child_text(dl_node, "NDHDon", "NBan", "DChi")
        issue_date = _find_child_text(dl_node, "TTChung", "NLap")
        currency = _find_child_text(dl_node, "TTChung", "DVTTe") or "VND"
        form_code = _find_child_text(dl_node, "TTChung", "KHMSHDon") or _find_child_text(
            dl_node, "TTChung", "MSHDon"
        )
        serial = _find_child_text(dl_node, "TTChung", "KHHDon") or _find_child_text(
            dl_node, "TTChung", "KHDon"
        )
        inv_no = _find_child_text(dl_node, "TTChung", "SHDon")
        prefix = f"{form_code or ''}{serial or ''}".strip()
        full_invoice_no = (
            f"{prefix}-{inv_no}" if (prefix and inv_no) else (inv_no or prefix or None)
        )

        subtotal_str = _find_child_text(dl_node, "NDHDon", "TToan", "TgTCThue")
        tax_str = _find_child_text(dl_node, "NDHDon", "TToan", "TgTThue")
        total_str = _find_child_text(dl_node, "NDHDon", "TToan", "TgTTTBSo")
        mccqt = _find_child_text(root, "MCCQT") or _find_child_text(dl_node, "MCCQT")

        if not seller and not total_str:
            return None

        synth_entries = [
            ("L01", f"Seller: {seller or ''} (MST: {mst or ''})"),
            ("L02", f"Address: {addr or ''}"),
            ("L03", f"Date: {issue_date or ''} | Invoice: {full_invoice_no or ''}"),
            ("L04", f"Subtotal: {subtotal_str or '0'} {currency}"),
            ("L05", f"VAT: {tax_str or '0'} {currency}"),
            ("L06", f"Total: {total_str or ''} {currency}"),
        ]
        ocr_lines = tuple(
            OcrTextLine(text=txt, bbox=BoundingBox(10, i * 28, 460, i * 28 + 22))
            for i, (_, txt) in enumerate(synth_entries, start=1)
        )
        spatial_lines = tuple(
            SpatialReceiptLine(
                line_id=lid, text=txt, bbox=BoundingBox(10, i * 28, 460, i * 28 + 22)
            )
            for i, (lid, txt) in enumerate(synth_entries, start=1)
        )
        spatial_text = "\n".join(f"[{lid}] {txt}" for lid, txt in synth_entries)
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 3)

        raw_ext = RawStructuredExtraction(
            seller_raw=seller,
            seller_address_raw=addr,
            timestamp_raw=issue_date,
            total_cost_raw=total_str,
            currency_raw=currency,
            seller_line_ids=("L01",) if seller else (),
            seller_address_line_ids=("L02",) if addr else (),
            timestamp_line_ids=("L03",) if issue_date else (),
            total_cost_line_ids=("L06",) if total_str else (),
            seller_tax_id_raw=mst,
            invoice_number_raw=full_invoice_no,
            tax_authority_code_raw=mccqt,
            subtotal_amount_raw=_parse_dec(subtotal_str),
            tax_amount_raw=_parse_dec(tax_str),
        )
        return PipelineExecutionOutput(
            pipeline_code="FAST_XML_1450",
            ocr_model_version="gdt-1450-xml",
            llm_model_version="deterministic-xpath",
            ocr_lines=ocr_lines,
            spatial_lines=spatial_lines,
            spatial_text=spatial_text,
            raw_extraction=raw_ext,
            ocr_latency_ms=elapsed_ms,
            llm_latency_ms=0.0,
            total_latency_ms=elapsed_ms,
            estimated_cost_usd=0.0,
        )
