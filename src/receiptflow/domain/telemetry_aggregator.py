"""In-memory SRE telemetry aggregator tracking stage latencies plus drift ratios."""

import threading
import time
from collections import deque
from dataclasses import dataclass
from typing import Protocol


class SloTargetProtocol(Protocol):
    """Minimal protocol read when rendering Prometheus gauges."""

    @property
    def latency_threshold_ms(self) -> float:
        """Return target latency ceiling in milliseconds."""


@dataclass(frozen=True)
class ExtractionEventSample:
    """Single observed extraction telemetry event."""

    observed_at: float
    succeeded: bool
    ocr_ms: float
    llm_ms: float
    total_ms: float
    had_ambiguous_amount: bool


@dataclass(frozen=True)
class WindowMetrics:
    """Rolling observation window metrics for SRE burn-rate calculation."""

    total_extractions: int
    failed_extractions: int
    slow_extractions: int
    ambiguous_amount_count: int
    avg_ocr_ms: float
    avg_llm_ms: float
    total_reviews: int
    human_edited_reviews: int
    total_sync_attempts: int
    failed_sync_attempts: int


@dataclass(frozen=True)
class TelemetrySnapshot:
    """Point-in-time snapshot combining long window, short window, lifetime totals."""

    lifetime_extractions: int
    lifetime_reviews: int
    lifetime_syncs: int
    long_window: WindowMetrics
    short_window: WindowMetrics


class TelemetryAggregator:
    """Thread-safe rolling telemetry collector exporting Prometheus text metrics."""

    def __init__(
        self,
        long_window_seconds: int = 3600,
        short_window_seconds: int = 300,
        max_samples: int = 5000,
    ) -> None:
        self._long_sec = long_window_seconds
        self._short_sec = short_window_seconds
        self._lock = threading.Lock()
        self._extractions: deque[ExtractionEventSample] = deque(maxlen=max_samples)
        self._reviews: deque[tuple[float, bool]] = deque(maxlen=max_samples)
        self._syncs: deque[tuple[float, bool]] = deque(maxlen=max_samples)
        self._lifetime_extractions = 0
        self._lifetime_reviews = 0
        self._lifetime_syncs = 0

    def record_extraction(
        self,
        *,
        succeeded: bool,
        ocr_ms: float,
        llm_ms: float,
        total_ms: float,
        had_ambiguous_amount: bool,
        now_ts: float | None = None,
    ) -> None:
        """Record one completed or failed AI extraction run."""
        ts = time.time() if now_ts is None else now_ts
        with self._lock:
            self._lifetime_extractions += 1
            self._extractions.append(
                ExtractionEventSample(
                    observed_at=ts,
                    succeeded=succeeded,
                    ocr_ms=ocr_ms,
                    llm_ms=llm_ms,
                    total_ms=total_ms,
                    had_ambiguous_amount=had_ambiguous_amount,
                )
            )

    def record_review(self, *, human_edited: bool, now_ts: float | None = None) -> None:
        """Record one human reviewer decision tracking field correction drift."""
        ts = time.time() if now_ts is None else now_ts
        with self._lock:
            self._lifetime_reviews += 1
            self._reviews.append((ts, human_edited))

    def record_sync(self, *, succeeded: bool, now_ts: float | None = None) -> None:
        """Record one downstream Google Sheets / n8n synchronization outcome."""
        ts = time.time() if now_ts is None else now_ts
        with self._lock:
            self._lifetime_syncs += 1
            self._syncs.append((ts, succeeded))

    def snapshot(
        self, latency_threshold_ms: float, now_ts: float | None = None
    ) -> TelemetrySnapshot:
        """Compute rolling long-window plus short-window metrics."""
        ts = time.time() if now_ts is None else now_ts
        with self._lock:
            ext_list = list(self._extractions)
            rev_list = list(self._reviews)
            syn_list = list(self._syncs)
            life_ext = self._lifetime_extractions
            life_rev = self._lifetime_reviews
            life_syn = self._lifetime_syncs

        return TelemetrySnapshot(
            lifetime_extractions=life_ext,
            lifetime_reviews=life_rev,
            lifetime_syncs=life_syn,
            long_window=self._compute_window(
                ext_list, rev_list, syn_list, ts - self._long_sec, latency_threshold_ms
            ),
            short_window=self._compute_window(
                ext_list, rev_list, syn_list, ts - self._short_sec, latency_threshold_ms
            ),
        )

    def render_prometheus(self, policy: SloTargetProtocol) -> str:
        """Format operational counters plus gauges in Prometheus 0.0.4 exposition text."""
        snap = self.snapshot(latency_threshold_ms=policy.latency_threshold_ms)
        sw = snap.short_window
        lines = [
            "# HELP receiptflow_extractions_total Total AI extraction runs executed.",
            "# TYPE receiptflow_extractions_total counter",
            f"receiptflow_extractions_total {snap.lifetime_extractions}",
            "# HELP receiptflow_reviews_total Total human review decisions recorded.",
            "# TYPE receiptflow_reviews_total counter",
            f"receiptflow_reviews_total {snap.lifetime_reviews}",
            "# HELP receiptflow_syncs_total Total Google Sheets sync callbacks processed.",
            "# TYPE receiptflow_syncs_total counter",
            f"receiptflow_syncs_total {snap.lifetime_syncs}",
            "# HELP receiptflow_short_window_ocr_avg_ms Rolling short-window OCR latency.",
            "# TYPE receiptflow_short_window_ocr_avg_ms gauge",
            f"receiptflow_short_window_ocr_avg_ms {sw.avg_ocr_ms:.2f}",
            "# HELP receiptflow_short_window_llm_avg_ms Rolling short-window LLM latency.",
            "# TYPE receiptflow_short_window_llm_avg_ms gauge",
            f"receiptflow_short_window_llm_avg_ms {sw.avg_llm_ms:.2f}",
        ]
        return "\n".join(lines) + "\n"

    @staticmethod
    def _compute_window(
        extractions: list[ExtractionEventSample],
        reviews: list[tuple[float, bool]],
        syncs: list[tuple[float, bool]],
        cutoff_ts: float,
        latency_threshold_ms: float,
    ) -> WindowMetrics:
        w_ext = [x for x in extractions if x.observed_at >= cutoff_ts]
        w_rev = [r for r in reviews if r[0] >= cutoff_ts]
        w_syn = [s for s in syncs if s[0] >= cutoff_ts]
        n_ext = len(w_ext)
        return WindowMetrics(
            total_extractions=n_ext,
            failed_extractions=sum(1 for x in w_ext if not x.succeeded),
            slow_extractions=sum(1 for x in w_ext if x.total_ms > latency_threshold_ms),
            ambiguous_amount_count=sum(1 for x in w_ext if x.had_ambiguous_amount),
            avg_ocr_ms=round(sum(x.ocr_ms for x in w_ext) / n_ext, 2) if n_ext else 0.0,
            avg_llm_ms=round(sum(x.llm_ms for x in w_ext) / n_ext, 2) if n_ext else 0.0,
            total_reviews=len(w_rev),
            human_edited_reviews=sum(1 for _, edited in w_rev if edited),
            total_sync_attempts=len(w_syn),
            failed_sync_attempts=sum(1 for _, ok in w_syn if not ok),
        )
