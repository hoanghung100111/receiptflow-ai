"""Observability telemetry port decoupling application use cases from OTel/Prometheus."""

from typing import Protocol


class TelemetryPort(Protocol):
    """Records operational extraction, review, synchronization metrics plus trace context."""

    def record_extraction(
        self,
        *,
        succeeded: bool,
        pipeline_code: str,
        ocr_ms: float,
        llm_ms: float,
        total_ms: float,
        had_ambiguous_amount: bool,
        input_tokens: int = 0,
        output_tokens: int = 0,
        cost_usd: float = 0.0,
    ) -> None:
        """Emit extraction latency, token usage, outcome metrics."""

    def record_review(self, *, human_edited: bool, decision_type: str = "APPROVE") -> None:
        """Emit reviewer decision plus human correction drift metrics."""

    def record_sync(self, *, succeeded: bool, target_system: str = "GOOGLE_SHEETS") -> None:
        """Emit downstream accounting synchronization outcome metrics."""

    def current_trace_parent(self) -> str | None:
        """Capture W3C traceparent header for cross-process queue propagation."""
