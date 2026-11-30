"""Cloud OCR, structured LLM, end-to-end extraction pipeline port protocols."""

from typing import Protocol

from receiptflow.domain.value_objects import (
    OcrTextLine,
    PipelineExecutionOutput,
    RawStructuredExtraction,
)


class OcrEnginePort(Protocol):
    """Cloud OCR engine recognizing receipt text regions with 2D bounding boxes."""

    @property
    def model_version(self) -> str:
        """Return provider model identifier."""

    def recognize_receipt(
        self, image_bytes: bytes, mime_type: str
    ) -> tuple[tuple[OcrTextLine, ...], float]:
        """Return detected OCR text boxes paired with latency in milliseconds."""


class StructuredExtractorPort(Protocol):
    """Cloud LLM extracting canonical receipt JSON from spatial [Lxx] OCR text."""

    @property
    def model_version(self) -> str:
        """Return LLM model identifier."""

    def extract_from_spatial_text(
        self, spatial_ocr_text: str, prompt_template: str
    ) -> tuple[RawStructuredExtraction, float, float]:
        """Return structured fields, latency in milliseconds, estimated USD cost."""


class ExtractionPipelinePort(Protocol):
    """Unified contract implemented by Pipeline A, Pipeline B, Pipeline C."""

    @property
    def pipeline_code(self) -> str:
        """Return canonical pipeline code (A_paddle_vl_llm, B_direct_vlm, C_unlimited_ocr_llm)."""

    def execute(self, image_bytes: bytes, mime_type: str) -> PipelineExecutionOutput:
        """Execute full receipt extraction returning structured output plus telemetry."""
