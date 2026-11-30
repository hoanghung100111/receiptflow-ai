"""AIOps incident diagnostician localizing SRE multi-burn-rate SLO plus drift faults."""

from dataclasses import dataclass

from receiptflow.domain.telemetry_aggregator import TelemetrySnapshot, WindowMetrics


@dataclass(frozen=True)
class SloPolicy:
    """Google SRE multi-window burn-rate plus receipt drift policy."""

    availability_target: float = 0.99
    latency_target: float = 0.95
    latency_threshold_ms: float = 8000.0
    long_window_seconds: int = 3600
    short_window_seconds: int = 300
    page_burn_rate: float = 14.4
    ticket_burn_rate: float = 3.0
    max_human_correction_drift_ratio: float = 0.25
    max_ambiguous_amount_ratio: float = 0.30
    max_sync_failure_ratio: float = 0.10
    minimum_events_for_alert: int = 5


@dataclass(frozen=True)
class IncidentDiagnosis:
    """Automated root-cause diagnosis paired with actionable runbook guidance."""

    severity: str
    fault_domain: str
    summary: str
    availability_burn_rate_long: float
    availability_burn_rate_short: float
    latency_burn_rate_long: float
    latency_burn_rate_short: float
    human_correction_ratio: float
    ambiguous_amount_ratio: float
    sync_failure_ratio: float
    runbook_actions: tuple[str, ...]


class IncidentDiagnostician:
    """Evaluates TelemetrySnapshot to pinpoint Cloud OCR, LLM, Sync, or Data Drift issues."""

    def __init__(self, policy: SloPolicy) -> None:
        self._policy = policy

    def diagnose(self, snapshot: TelemetrySnapshot) -> IncidentDiagnosis:
        """Compute burn rates plus drift ratios returning prioritized diagnosis."""
        lw = snapshot.long_window
        sw = snapshot.short_window
        err_budget = max(1e-6, 1.0 - self._policy.availability_target)
        lat_budget = max(1e-6, 1.0 - self._policy.latency_target)

        avail_long = self._burn_rate(lw.failed_extractions, lw.total_extractions, err_budget)
        avail_short = self._burn_rate(sw.failed_extractions, sw.total_extractions, err_budget)
        lat_long = self._burn_rate(lw.slow_extractions, lw.total_extractions, lat_budget)
        lat_short = self._burn_rate(sw.slow_extractions, sw.total_extractions, lat_budget)

        correction_ratio = (
            sw.human_edited_reviews / sw.total_reviews if sw.total_reviews > 0 else 0.0
        )
        ambig_ratio = (
            sw.ambiguous_amount_count / sw.total_extractions if sw.total_extractions > 0 else 0.0
        )
        sync_fail_ratio = (
            sw.failed_sync_attempts / sw.total_sync_attempts if sw.total_sync_attempts > 0 else 0.0
        )

        if sw.total_extractions >= self._policy.minimum_events_for_alert:
            avail_sev = self._window_severity(avail_long, avail_short)
            lat_sev = self._window_severity(lat_long, lat_short)
            slo_sev = self._max_severity(avail_sev, lat_sev)
            if slo_sev != "HEALTHY":
                domain, summary, actions = self._localize_slo_fault(sw, avail_sev)
                return IncidentDiagnosis(
                    severity=slo_sev,
                    fault_domain=domain,
                    summary=summary,
                    availability_burn_rate_long=avail_long,
                    availability_burn_rate_short=avail_short,
                    latency_burn_rate_long=lat_long,
                    latency_burn_rate_short=lat_short,
                    human_correction_ratio=round(correction_ratio, 4),
                    ambiguous_amount_ratio=round(ambig_ratio, 4),
                    sync_failure_ratio=round(sync_fail_ratio, 4),
                    runbook_actions=actions,
                )

        if (
            sw.total_sync_attempts >= self._policy.minimum_events_for_alert
            and sync_fail_ratio > self._policy.max_sync_failure_ratio
        ):
            return IncidentDiagnosis(
                severity="TICKET",
                fault_domain="SHEETS_SYNC_OUTAGE",
                summary="Elevated Google Sheets / n8n webhook synchronization failures.",
                availability_burn_rate_long=avail_long,
                availability_burn_rate_short=avail_short,
                latency_burn_rate_long=lat_long,
                latency_burn_rate_short=lat_short,
                human_correction_ratio=round(correction_ratio, 4),
                ambiguous_amount_ratio=round(ambig_ratio, 4),
                sync_failure_ratio=round(sync_fail_ratio, 4),
                runbook_actions=(
                    "Inspect n8n workflow execution logs plus Google Sheets API quota.",
                    "Verify expense_case_id idempotency lookup before redriving outbox events.",
                ),
            )

        if (
            sw.total_reviews >= self._policy.minimum_events_for_alert
            and correction_ratio > self._policy.max_human_correction_drift_ratio
        ):
            return IncidentDiagnosis(
                severity="TICKET",
                fault_domain="HUMAN_CORRECTION_DRIFT",
                summary="Reviewer field-edit rate exceeded drift threshold on recent receipts.",
                availability_burn_rate_long=avail_long,
                availability_burn_rate_short=avail_short,
                latency_burn_rate_long=lat_long,
                latency_burn_rate_short=lat_short,
                human_correction_ratio=round(correction_ratio, 4),
                ambiguous_amount_ratio=round(ambig_ratio, 4),
                sync_failure_ratio=round(sync_fail_ratio, 4),
                runbook_actions=(
                    "Export edited review_decision records into golden regression manifest.",
                    "Re-evaluate prompts plus normalization rules on new merchant layouts.",
                ),
            )

        return IncidentDiagnosis(
            severity="HEALTHY",
            fault_domain="NONE",
            summary="All extraction SLO burn rates, sync callbacks, drift signals nominal.",
            availability_burn_rate_long=avail_long,
            availability_burn_rate_short=avail_short,
            latency_burn_rate_long=lat_long,
            latency_burn_rate_short=lat_short,
            human_correction_ratio=round(correction_ratio, 4),
            ambiguous_amount_ratio=round(ambig_ratio, 4),
            sync_failure_ratio=round(sync_fail_ratio, 4),
            runbook_actions=(),
        )

    @staticmethod
    def _burn_rate(bad_events: int, total_events: int, allowed_rate: float) -> float:
        if total_events <= 0:
            return 0.0
        return round((bad_events / total_events) / allowed_rate, 4)

    def _window_severity(self, long_burn: float, short_burn: float) -> str:
        if long_burn >= self._policy.page_burn_rate and short_burn >= self._policy.page_burn_rate:
            return "PAGE"
        if (
            long_burn >= self._policy.ticket_burn_rate
            and short_burn >= self._policy.ticket_burn_rate
        ):
            return "TICKET"
        return "HEALTHY"

    @staticmethod
    def _max_severity(first: str, second: str) -> str:
        rank = {"HEALTHY": 0, "TICKET": 1, "PAGE": 2}
        return first if rank[first] >= rank[second] else second

    @staticmethod
    def _localize_slo_fault(sw: WindowMetrics, avail_sev: str) -> tuple[str, str, tuple[str, ...]]:
        if sw.avg_ocr_ms >= sw.avg_llm_ms and sw.avg_ocr_ms > 0.0:
            return (
                "UPSTREAM_OCR_DEGRADATION",
                "Multi-window SLO burn dominated by Cloud OCR stage latency or 5xx errors.",
                (
                    "Check Cloud PaddleOCR-VL / Unlimited-OCR API status plus API key quota.",
                    "Switch active_pipeline in configs/pipelines.toml to B_direct_vlm if needed.",
                ),
            )
        if avail_sev != "HEALTHY":
            return (
                "UPSTREAM_LLM_AVAILABILITY_BREACH",
                "Elevated extraction error budget burn across both observation windows.",
                (
                    "Inspect Cloud LLM API 429/503 logs filtered by correlation_id.",
                    "Confirm manual fallback review queue remains operational.",
                ),
            )
        return (
            "UPSTREAM_LLM_LATENCY_DEGRADATION",
            "LLM structured extraction tail latency exceeded SLO budget.",
            (
                "Verify Strict JSON Schema constrained decoding plus HTTP/2 connection pooling.",
                "Lower max_image_side_px or max_output_tokens in configs/pipelines.toml.",
            ),
        )
