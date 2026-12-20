"""Deterministic e-invoice XML plus QR code fast-path extraction port protocols."""

from typing import Protocol

from receiptflow.domain.value_objects import PipelineExecutionOutput


class DeterministicReceiptParserPort(Protocol):
    """Zero-cost local parser extracting structured receipt fields from XML or QR media."""

    def try_parse_xml(self, raw_bytes: bytes) -> PipelineExecutionOutput | None:
        """Parse GDT 1450/QD-TCT XML e-invoice returning PipelineExecutionOutput if valid."""

    def try_parse_qr_image(self, image_bytes: bytes) -> PipelineExecutionOutput | None:
        """Decode structured e-invoice QR code on receipt image if present."""
