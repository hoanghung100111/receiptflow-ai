"""Background worker use case executing Cloud AI extraction with bounded fallback."""

import logging
import uuid
from datetime import UTC, datetime

from receiptflow.domain.entities import ExtractionRun, Job
from receiptflow.domain.enums import ExtractionRunStatus, JobStatus, RiskFlag
from receiptflow.domain.exceptions import ExternalDependencyError, ReceiptFlowError
from receiptflow.domain.normalization import ReceiptFieldNormalizer
from receiptflow.domain.telemetry_aggregator import TelemetryAggregator
from receiptflow.domain.verification import ReceiptVerificationService
from receiptflow.ports.ai_extraction import ExtractionPipelinePort
from receiptflow.ports.repositories import CaseRepositoryPort, JobQueuePort
from receiptflow.ports.storage import ReceiptStoragePort

logger = logging.getLogger(__name__)


def _utc_now_iso() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


class ProcessExtractionUseCase:
    """Claims queued extraction jobs executing OCR/LLM normalization plus risk verification."""

    def __init__(
        self,
        *,
        repo: CaseRepositoryPort,
        queue: JobQueuePort,
        storage: ReceiptStoragePort,
        pipeline: ExtractionPipelinePort,
        normalizer: ReceiptFieldNormalizer,
        verifier: ReceiptVerificationService,
        telemetry: TelemetryAggregator,
        prompt_sha256: str,
        config_sha256: str,
        lease_seconds: int = 60,
        retry_backoff_seconds: float = 2.0,
    ) -> None:
        self._repo = repo
        self._queue = queue
        self._storage = storage
        self._pipeline = pipeline
        self._normalizer = normalizer
        self._verifier = verifier
        self._telemetry = telemetry
        self._prompt_sha256 = prompt_sha256
        self._config_sha256 = config_sha256
        self._lease_seconds = lease_seconds
        self._retry_backoff_seconds = retry_backoff_seconds

    def process_next_job(self, worker_id: str) -> bool:
        """Claim one job returning True when work was processed, False when queue empty."""
        now_iso = _utc_now_iso()
        job = self._queue.claim_next_job(worker_id, self._lease_seconds, now_iso)
        if job is None:
            return False

        snapshot = self._repo.get_case_snapshot(job.expense_case_id)
        if snapshot is None:
            return True

        target_ver = next(
            (v for v in snapshot.versions if v.submission_version_id == job.submission_version_id),
            None,
        )
        if target_ver is None:
            return True

        extracting_case = self._queue.mark_case_extracting(job.expense_case_id, now_iso)
        image_bytes, mime_type = self._storage.read_receipt_bytes(target_ver.storage_key)

        try:
            output = self._pipeline.execute(image_bytes, mime_type)
        except ExternalDependencyError as exc:
            self._handle_pipeline_failure(
                job=job,
                extracting_case=extracting_case,
                submission_version_id=target_ver.submission_version_id,
                error_code=exc.error_code,
                error_message=str(exc),
                retryable=exc.retryable,
            )
            return True
        except ReceiptFlowError as exc:
            self._handle_pipeline_failure(
                job=job,
                extracting_case=extracting_case,
                submission_version_id=target_ver.submission_version_id,
                error_code=exc.error_code,
                error_message=str(exc),
                retryable=False,
            )
            return True

        raw = output.raw_extraction
        seller_norm = self._normalizer.normalize_text_display(raw.seller_raw)
        addr_norm = self._normalizer.normalize_text_display(raw.seller_address_raw)
        ts_norm = self._normalizer.normalize_timestamp(raw.timestamp_raw)
        amt_res = self._normalizer.normalize_amount(raw.total_cost_raw)
        currency = amt_res.currency or raw.currency_raw

        verification = self._verifier.verify(
            seller_normalized=seller_norm,
            timestamp_normalized=ts_norm,
            total_cost_normalized=amt_res.amount,
            spatial_lines_text=[f"[{row.line_id}] {row.text}" for row in output.spatial_lines],
            sharpness_score=target_ver.sharpness_score,
            is_duplicate_image=target_ver.is_duplicate_warning,
        )

        done_iso = _utc_now_iso()
        run = ExtractionRun(
            extraction_run_id=str(uuid.uuid4()),
            submission_version_id=target_ver.submission_version_id,
            pipeline_code=output.pipeline_code,
            ocr_model_version=output.ocr_model_version,
            llm_model_version=output.llm_model_version,
            prompt_sha256=self._prompt_sha256,
            config_sha256=self._config_sha256,
            spatial_text=output.spatial_text,
            seller_raw=raw.seller_raw,
            seller_normalized=seller_norm,
            seller_address_raw=raw.seller_address_raw,
            seller_address_normalized=addr_norm,
            timestamp_raw=raw.timestamp_raw,
            timestamp_normalized=ts_norm,
            total_cost_raw=raw.total_cost_raw,
            total_cost_normalized=amt_res.amount,
            currency=currency,
            evidence_map=output.build_evidence_map(),
            risk_flags=verification.risk_flags,
            ocr_latency_ms=output.ocr_latency_ms,
            llm_latency_ms=output.llm_latency_ms,
            total_latency_ms=output.total_latency_ms,
            estimated_cost_usd=output.estimated_cost_usd,
            run_status=ExtractionRunStatus.SUCCEEDED,
            error_code=None,
            created_at=done_iso,
        )
        ready_case = extracting_case.mark_ready_for_review(done_iso)
        self._repo.save_extraction_outcome(ready_case, run, job.job_id)

        self._telemetry.record_extraction(
            succeeded=True,
            ocr_ms=output.ocr_latency_ms,
            llm_ms=output.llm_latency_ms,
            total_ms=output.total_latency_ms,
            had_ambiguous_amount=RiskFlag.AMBIGUOUS_AMOUNT in verification.risk_flags,
        )
        return True

    def _handle_pipeline_failure(
        self,
        *,
        job: Job,
        extracting_case: object,
        submission_version_id: str,
        error_code: str,
        error_message: str,
        retryable: bool,
    ) -> None:
        now_iso = _utc_now_iso()
        backoff = self._retry_backoff_seconds * (2 ** max(0, job.attempt_count - 1))
        updated_job = self._queue.reschedule_or_dead_letter(
            job,
            error_code=error_code,
            error_message=error_message,
            retryable=retryable,
            backoff_seconds=backoff,
            now_iso=now_iso,
        )
        self._telemetry.record_extraction(
            succeeded=False,
            ocr_ms=0.0,
            llm_ms=0.0,
            total_ms=0.0,
            had_ambiguous_amount=False,
        )
        logger.warning(
            "Extraction attempt %d/%d failed for job %s: %s",
            job.attempt_count,
            job.max_attempts,
            job.job_id,
            error_message,
        )
        if updated_job.job_status == JobStatus.DEAD_LETTER:
            from receiptflow.domain.entities import ExpenseCase

            assert isinstance(extracting_case, ExpenseCase)
            fallback_case = extracting_case.mark_extraction_failed_with_manual_fallback(now_iso)
            fallback_run = ExtractionRun(
                extraction_run_id=str(uuid.uuid4()),
                submission_version_id=submission_version_id,
                pipeline_code=self._pipeline.pipeline_code,
                ocr_model_version="unavailable",
                llm_model_version="unavailable",
                prompt_sha256=self._prompt_sha256,
                config_sha256=self._config_sha256,
                spatial_text="",
                seller_raw=None,
                seller_normalized=None,
                seller_address_raw=None,
                seller_address_normalized=None,
                timestamp_raw=None,
                timestamp_normalized=None,
                total_cost_raw=None,
                total_cost_normalized=None,
                currency=None,
                evidence_map={},
                risk_flags=(RiskFlag.MANUAL_ENTRY_FALLBACK,),
                ocr_latency_ms=0.0,
                llm_latency_ms=0.0,
                total_latency_ms=0.0,
                estimated_cost_usd=0.0,
                run_status=ExtractionRunStatus.FAILED,
                error_code=error_code,
                created_at=now_iso,
            )
            self._repo.save_extraction_outcome(fallback_case, fallback_run, job.job_id)
