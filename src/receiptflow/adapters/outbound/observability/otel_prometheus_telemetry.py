"""OpenTelemetry GenAI plus Prometheus metrics adapter implementing TelemetryPort."""

from opentelemetry import trace
from prometheus_client import CollectorRegistry, Counter, Histogram, generate_latest

from receiptflow.domain.telemetry_aggregator import TelemetryAggregator


class OtelPrometheusTelemetryAdapter:
    """Emits OpenTelemetry gen_ai.* span attributes alongside Prometheus OpenMetrics."""

    def __init__(
        self,
        *,
        service_name: str = "receiptflow-ai",
        aggregator: TelemetryAggregator | None = None,
    ) -> None:
        self._tracer = trace.get_tracer(service_name)
        self._aggregator = aggregator or TelemetryAggregator()
        self._registry = CollectorRegistry()

        self._extractions = Counter(
            "receiptflow_extractions_total",
            "Total receipt extraction attempts partitioned by pipeline plus status",
            labelnames=("pipeline", "status"),
            registry=self._registry,
        )
        self._extraction_ms = Histogram(
            "receiptflow_extraction_duration_ms",
            "End-to-end receipt extraction latency in milliseconds",
            labelnames=("pipeline",),
            buckets=(50, 150, 500, 1500, 3000, 6000, 11000, 20000, 45000),
            registry=self._registry,
        )
        self._tokens = Counter(
            "receiptflow_llm_tokens_total",
            "Total Cloud LLM/VLM input or output tokens consumed",
            labelnames=("pipeline", "direction"),
            registry=self._registry,
        )
        self._reviews = Counter(
            "receiptflow_reviews_total",
            "Total reviewer decisions partitioned by decision type plus edited flag",
            labelnames=("decision_type", "edited"),
            registry=self._registry,
        )
        self._syncs = Counter(
            "receiptflow_syncs_total",
            "Total downstream accounting sync outcomes",
            labelnames=("target_system", "status"),
            registry=self._registry,
        )

    @property
    def aggregator(self) -> TelemetryAggregator:
        """Return rolling window aggregator supporting AIOps RCA diagnostics."""
        return self._aggregator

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
        """Record Prometheus counters/histograms plus OpenTelemetry GenAI span attributes."""
        status_label = "succeeded" if succeeded else "failed"
        self._extractions.labels(pipeline=pipeline_code, status=status_label).inc()
        if total_ms > 0:
            self._extraction_ms.labels(pipeline=pipeline_code).observe(total_ms)
        if input_tokens > 0:
            self._tokens.labels(pipeline=pipeline_code, direction="input").inc(input_tokens)
        if output_tokens > 0:
            self._tokens.labels(pipeline=pipeline_code, direction="output").inc(output_tokens)

        with self._tracer.start_as_current_span("receiptflow.extraction") as span:
            span.set_attribute("gen_ai.operation.name", "receipt_extraction")
            span.set_attribute("gen_ai.request.model", pipeline_code)
            span.set_attribute("gen_ai.usage.input_tokens", input_tokens)
            span.set_attribute("gen_ai.usage.output_tokens", output_tokens)
            span.set_attribute("receiptflow.extraction.succeeded", succeeded)
            span.set_attribute("receiptflow.extraction.cost_usd", cost_usd)
            span.set_attribute("receiptflow.extraction.total_ms", total_ms)

        self._aggregator.record_extraction(
            succeeded=succeeded,
            ocr_ms=ocr_ms,
            llm_ms=llm_ms,
            total_ms=total_ms,
            had_ambiguous_amount=had_ambiguous_amount,
        )

    def record_review(self, *, human_edited: bool, decision_type: str = "APPROVE") -> None:
        """Record reviewer decision counters plus correction drift."""
        self._reviews.labels(
            decision_type=decision_type, edited="true" if human_edited else "false"
        ).inc()
        self._aggregator.record_review(human_edited=human_edited)

    def record_sync(self, *, succeeded: bool, target_system: str = "GOOGLE_SHEETS") -> None:
        """Record accounting synchronization counters."""
        self._syncs.labels(
            target_system=target_system, status="succeeded" if succeeded else "failed"
        ).inc()
        self._aggregator.record_sync(succeeded=succeeded)

    def current_trace_parent(self) -> str | None:
        """Return active W3C traceparent string when an OpenTelemetry span is recording."""
        span = trace.get_current_span()
        ctx = span.get_span_context()
        if not ctx or not ctx.is_valid:
            return None
        return f"00-{ctx.trace_id:032x}-{ctx.span_id:016x}-01"

    def render_prometheus_metrics(self) -> bytes:
        """Render standard Prometheus exposition format payload."""
        return bytes(generate_latest(self._registry))
