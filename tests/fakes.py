"""Deterministic in-memory fake adapters implementing Hexagonal ports for unit tests."""

import hashlib
from collections.abc import Sequence
from pathlib import Path

from receiptflow.domain.entities import OutboxEvent
from receiptflow.domain.exceptions import ExternalDependencyError, ValidationDomainError
from receiptflow.domain.spatial_layout import SpatialLayoutBuilder
from receiptflow.domain.value_objects import (
    BoundingBox,
    ManifestRecord,
    OcrTextLine,
    PipelineExecutionOutput,
    RawStructuredExtraction,
    StoredReceiptImage,
)
from receiptflow.ports.automation import SinkDispatchResult


class InMemoryReceiptStorageAdapter:
    """In-memory ReceiptStoragePort fake."""

    def __init__(self, sharpness_score: float = 80.0) -> None:
        self._blobs: dict[str, tuple[bytes, str]] = {}
        self._sharpness = sharpness_score

    def store_receipt(
        self,
        raw_bytes: bytes,
        declared_mime_type: str,
        *,
        case_code: str,
        version_number: int,
    ) -> StoredReceiptImage:
        if not raw_bytes:
            raise ValidationDomainError("Empty receipt image file")
        sha = hashlib.sha256(raw_bytes).hexdigest()
        key = f"{case_code}/v{version_number}_{sha[:12]}.jpg"
        self._blobs[key] = (raw_bytes, declared_mime_type)
        return StoredReceiptImage(
            storage_key=key,
            mime_type=declared_mime_type,
            file_size_bytes=len(raw_bytes),
            image_sha256=sha,
            image_dhash=sha[:16],
            sharpness_score=self._sharpness,
            normalized_bytes=raw_bytes,
        )

    def read_receipt_bytes(self, storage_key: str) -> tuple[bytes, str]:
        return self._blobs[storage_key]


class FakeExtractionPipelineAdapter:
    """Configurable ExtractionPipelinePort fake simulating Cloud OCR + LLM."""

    def __init__(self, *, fail_times: int = 0, retryable: bool = True) -> None:
        self._fail_remaining = fail_times
        self._retryable = retryable

    @property
    def pipeline_code(self) -> str:
        return "A_paddle_vl_llm"

    def execute(self, image_bytes: bytes, mime_type: str) -> PipelineExecutionOutput:
        if self._fail_remaining > 0:
            self._fail_remaining -= 1
            raise ExternalDependencyError("Simulated Cloud API timeout", retryable=self._retryable)

        ocr_lines = (
            OcrTextLine("NHÀ SÁCH MINH AN", BoundingBox(20, 10, 220, 30)),
            OcrTextLine("Cầu Giấy, Hà Nội", BoundingBox(20, 40, 210, 60)),
            OcrTextLine("15/11/2026 - 14:30", BoundingBox(20, 70, 200, 90)),
            OcrTextLine("Tổng thanh toán: 185.000đ", BoundingBox(20, 120, 260, 140)),
        )
        spatial_lines, spatial_text = SpatialLayoutBuilder().build_lines(ocr_lines)
        raw_ext = RawStructuredExtraction(
            seller_raw="Nhà sách Minh An",
            seller_address_raw="Cầu Giấy, Hà Nội",
            timestamp_raw="15/11/2026 - 14:30",
            total_cost_raw="185.000đ",
            currency_raw="VND",
            seller_line_ids=("L01",),
            seller_address_line_ids=("L02",),
            timestamp_line_ids=("L03",),
            total_cost_line_ids=("L04",),
        )
        return PipelineExecutionOutput(
            pipeline_code="A_paddle_vl_llm",
            ocr_model_version="PaddleOCR-VL-1.6",
            llm_model_version="gemini-2.5-flash",
            ocr_lines=ocr_lines,
            spatial_lines=spatial_lines,
            spatial_text=spatial_text,
            raw_extraction=raw_ext,
            ocr_latency_ms=420.0,
            llm_latency_ms=610.0,
            total_latency_ms=1030.0,
            estimated_cost_usd=0.00032,
        )


class FakeAutomationWebhookAdapter:
    """In-memory AsyncSyncSinkPort fake capturing dispatched events."""

    def __init__(self, *, should_fail: bool = False) -> None:
        self.dispatched: list[OutboxEvent] = []
        self.should_fail = should_fail

    def dispatch_event(self, event: OutboxEvent) -> str | None:
        if self.should_fail:
            raise ExternalDependencyError("n8n webhook unreachable")
        self.dispatched.append(event)
        return f"n8n-exec-{len(self.dispatched)}"

    async def dispatch_event_async(self, event: OutboxEvent) -> SinkDispatchResult:
        exec_id = self.dispatch_event(event)
        return SinkDispatchResult(
            target_system="N8N_WEBHOOK",
            external_row_ref=None,
            execution_id=exec_id,
            is_direct_final_sync=False,
        )


class FakeDatasetManifestAdapter:
    """In-memory DatasetManifestPort fake."""

    def __init__(self, records: Sequence[ManifestRecord]) -> None:
        self._records = tuple(records)

    def load_manifest(self) -> tuple[tuple[ManifestRecord, ...], str]:
        return self._records, "e" * 64

    def read_sample_image(self, record: ManifestRecord) -> tuple[bytes, str]:
        return f"fake-image-{record.document_id}".encode(), "image/jpeg"

    @property
    def dataset_root(self) -> Path:
        return Path(".")
