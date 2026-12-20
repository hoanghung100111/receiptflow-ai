"""Asynchronous background extraction use case with XML/QR fast-path, fencing, STP policy."""

import asyncio
import logging
from contextlib import suppress
from decimal import Decimal

from receiptflow.application.extraction_artifacts import (
    build_manual_fallback_run,
    build_stp_approval_artifacts,
    build_succeeded_extraction_run,
    utc_now_iso,
)
from receiptflow.domain.entities import Job, OutboxEvent, ReviewDecision
from receiptflow.domain.enums import JobStatus, RiskFlag, SubmissionSourceKind
from receiptflow.domain.exceptions import ExternalDependencyError, ReceiptFlowError
from receiptflow.domain.normalization import ReceiptFieldNormalizer
from receiptflow.domain.policy_engine import ExpensePolicyEngine
from receiptflow.domain.value_objects import PipelineExecutionOutput
from receiptflow.domain.verification import ReceiptVerificationService
from receiptflow.ports.ai_extraction import ExtractionPipelinePort
from receiptflow.ports.async_repositories import (
    AsyncCaseRepositoryPort,
    AsyncJobQueuePort,
    ClaimedJobBundle,
)
from receiptflow.ports.deterministic_parsers import DeterministicReceiptParserPort
from receiptflow.ports.master_data import AsyncMasterDataRepositoryPort
from receiptflow.ports.storage import ReceiptStoragePort
from receiptflow.ports.telemetry import TelemetryPort

logger = logging.getLogger(__name__)


class AsyncProcessExtractionUseCase:
    """Drives fast-path XML/QR, fenced Cloud AI extraction, 3-layer dedup, policy STP."""

    def __init__(
        self,
        *,
        repo: AsyncCaseRepositoryPort,
        queue: AsyncJobQueuePort,
        storage: ReceiptStoragePort,
        pipeline: ExtractionPipelinePort,
        normalizer: ReceiptFieldNormalizer,
        verifier: ReceiptVerificationService,
        policy_engine: ExpensePolicyEngine,
        prompt_sha256: str,
        config_sha256: str,
        deterministic_parser: DeterministicReceiptParserPort | None = None,
        master_data_repo: AsyncMasterDataRepositoryPort | None = None,
        telemetry: TelemetryPort | None = None,
        lease_seconds: int = 90,
        heartbeat_interval_seconds: float = 25.0,
        retry_backoff_seconds: float = 2.0,
    ) -> None:
        self._repo = repo
        self._queue = queue
        self._storage = storage
        self._pipeline = pipeline
        self._normalizer = normalizer
        self._verifier = verifier
        self._policy = policy_engine
        self._prompt_sha256 = prompt_sha256
        self._config_sha256 = config_sha256
        self._det_parser = deterministic_parser
        self._master_data = master_data_repo
        self._telemetry = telemetry
        self._lease_seconds = lease_seconds
        self._heartbeat_sec = heartbeat_interval_seconds
        self._retry_backoff = retry_backoff_seconds

    async def process_next_job(self, worker_id: str) -> bool:
        """Claim next job bundle executing fast-path or fenced Cloud AI pipeline."""
        now_iso = utc_now_iso()
        bundle = await self._queue.claim_next_job_bundle(worker_id, self._lease_seconds, now_iso)
        if bundle is None:
            return False

        hb_stop = asyncio.Event()
        hb_task = asyncio.create_task(self._lease_heartbeat_loop(bundle.job, worker_id, hb_stop))
        try:
            await self._execute_claimed_bundle(bundle)
        finally:
            hb_stop.set()
            hb_task.cancel()
            with suppress(asyncio.CancelledError):
                await hb_task
        return True

    async def _execute_claimed_bundle(self, bundle: ClaimedJobBundle) -> None:
        ver = bundle.version
        raw_bytes, mime_type = await asyncio.to_thread(
            self._storage.read_receipt_bytes, ver.storage_key
        )

        output = await self._try_deterministic_fast_path(raw_bytes, ver.source_kind)
        if output is None:
            try:
                if hasattr(self._pipeline, "execute_async"):
                    output = await self._pipeline.execute_async(
                        raw_bytes, mime_type, allow_external_api=ver.allow_external_api
                    )
                else:
                    output = await asyncio.to_thread(self._pipeline.execute, raw_bytes, mime_type)
            except ExternalDependencyError as exc:
                await self._handle_failure(bundle, exc.error_code, str(exc), exc.retryable)
                return
            except ReceiptFlowError as exc:
                await self._handle_failure(bundle, exc.error_code, str(exc), False)
                return

        await self._finalize_success(bundle, output)

    async def _try_deterministic_fast_path(
        self, raw_bytes: bytes, source_kind: SubmissionSourceKind
    ) -> PipelineExecutionOutput | None:
        if self._det_parser is None:
            return None
        if source_kind == SubmissionSourceKind.EINVOICE_XML:
            return await asyncio.to_thread(self._det_parser.try_parse_xml, raw_bytes)
        return await asyncio.to_thread(self._det_parser.try_parse_qr_image, raw_bytes)

    async def _finalize_success(
        self, bundle: ClaimedJobBundle, output: PipelineExecutionOutput
    ) -> None:
        raw = output.raw_extraction
        seller_norm = self._normalizer.normalize_text_display(raw.seller_raw)
        addr_norm = self._normalizer.normalize_text_display(raw.seller_address_raw)
        ts_norm = self._normalizer.normalize_timestamp(raw.timestamp_raw)
        amt_res = self._normalizer.normalize_amount(raw.total_cost_raw)
        currency = amt_res.currency or raw.currency_raw or "VND"
        fx_rate, base_vnd = self._normalizer.compute_base_vnd(amt_res.amount, currency)

        sem_dup = await self._repo.has_semantic_duplicate(
            expense_case_id=bundle.case.expense_case_id,
            seller_normalized=seller_norm,
            receipt_date_iso=ts_norm,
            total_cost=amt_res.amount,
            seller_tax_id=raw.seller_tax_id_raw,
            invoice_number=raw.invoice_number_raw,
        )
        vis_dup = (
            await self._repo.find_visual_duplicate_dhash(
                bundle.version.image_dhash,
                max_hamming=5,
                exclude_case_id=bundle.case.expense_case_id,
            )
            is not None
            if bundle.version.image_dhash
            else False
        )
        verification = self._verifier.verify(
            seller_normalized=seller_norm,
            timestamp_normalized=ts_norm,
            total_cost_normalized=amt_res.amount,
            spatial_lines_text=[f"[{row.line_id}] {row.text}" for row in output.spatial_lines],
            sharpness_score=bundle.version.sharpness_score,
            is_duplicate_image=bundle.version.is_duplicate_warning,
            is_visual_dhash_duplicate=vis_dup,
            is_semantic_duplicate=sem_dup,
            is_suspicious_scale=amt_res.is_suspicious_scale,
            currency=currency,
        )

        evidence_map = output.build_evidence_map()
        has_grounded = bool(evidence_map.get("total_cost")) or output.pipeline_code.startswith(
            "FAST_"
        )
        report_budget_vnd: Decimal | None = None
        if bundle.case.expense_report_id:
            reports = await self._repo.list_expense_reports(
                submitter_user_id=bundle.case.submitter_user_id, limit=100
            )
            rep = next(
                (r for r in reports if r.expense_report_id == bundle.case.expense_report_id), None
            )
            if rep is not None and rep.advance_amount_vnd > Decimal("0"):
                report_budget_vnd = rep.advance_amount_vnd

        verdict = self._policy.evaluate(
            base_total_cost_vnd=base_vnd,
            risk_flags=verification.risk_flags,
            has_grounded_evidence=has_grounded,
            seller_present=bool(seller_norm),
            timestamp_present=bool(ts_norm),
            approved_report_budget_vnd=report_budget_vnd,
        )
        if self._master_data is not None:
            verdict = self._policy.apply_master_policies(
                verdict,
                await self._master_data.list_approval_policies(),
                category_code=bundle.case.category_code,
                base_total_cost_vnd=base_vnd,
            )
        all_flags = tuple(dict.fromkeys((*verification.risk_flags, *verdict.policy_flags)))
        done_iso = utc_now_iso()

        run = build_succeeded_extraction_run(
            submission_version_id=bundle.version.submission_version_id,
            output=output,
            prompt_sha256=self._prompt_sha256,
            config_sha256=self._config_sha256,
            seller_norm=seller_norm,
            addr_norm=addr_norm,
            ts_norm=ts_norm,
            amount=amt_res.amount,
            currency=currency,
            fx_rate=fx_rate,
            base_vnd=base_vnd,
            evidence_map=evidence_map,
            all_flags=all_flags,
            verification=verification,
            done_iso=done_iso,
        )

        auto_decision: ReviewDecision | None = None
        auto_outbox: OutboxEvent | None = None
        if verdict.should_auto_approve:
            updated_case = bundle.case.apply_auto_approval(done_iso)
            auto_decision, auto_outbox = build_stp_approval_artifacts(
                approved_case=updated_case,
                version_id=bundle.version.submission_version_id,
                version_number=bundle.version.version_number,
                run=run,
                done_iso=done_iso,
                trace_parent=self._telemetry.current_trace_parent() if self._telemetry else None,
            )
        else:
            updated_case = bundle.case.mark_ready_for_review(
                done_iso, approval_tier=verdict.required_approval_tier
            )

        won_fence = await self._repo.save_extraction_outcome(
            updated_case, run, bundle.job, auto_decision=auto_decision, auto_outbox=auto_outbox
        )
        if not won_fence:
            logger.warning(
                "Fenced stale worker commit for job %s (epoch=%d)",
                bundle.job.job_id,
                bundle.job.lease_epoch,
            )
            return

        if self._telemetry is not None:
            self._telemetry.record_extraction(
                succeeded=True,
                pipeline_code=output.pipeline_code,
                ocr_ms=output.ocr_latency_ms,
                llm_ms=output.llm_latency_ms,
                total_ms=output.total_latency_ms,
                had_ambiguous_amount=RiskFlag.AMBIGUOUS_AMOUNT in all_flags,
                input_tokens=output.input_tokens,
                output_tokens=output.output_tokens,
                cost_usd=output.estimated_cost_usd,
            )

    async def _handle_failure(
        self, bundle: ClaimedJobBundle, error_code: str, error_message: str, retryable: bool
    ) -> None:
        now_iso = utc_now_iso()
        backoff = self._retry_backoff * (2 ** max(0, bundle.job.attempt_count - 1))
        updated_job = await self._queue.reschedule_or_dead_letter(
            bundle.job,
            error_code=error_code,
            error_message=error_message,
            retryable=retryable,
            backoff_seconds=backoff,
            now_iso=now_iso,
        )
        if self._telemetry is not None:
            self._telemetry.record_extraction(
                succeeded=False,
                pipeline_code=self._pipeline.pipeline_code,
                ocr_ms=0.0,
                llm_ms=0.0,
                total_ms=0.0,
                had_ambiguous_amount=False,
            )
        if updated_job.job_status == JobStatus.DEAD_LETTER:
            fallback_case = bundle.case.mark_extraction_failed_with_manual_fallback(now_iso)
            fallback_run = build_manual_fallback_run(
                submission_version_id=bundle.version.submission_version_id,
                pipeline_code=self._pipeline.pipeline_code,
                prompt_sha256=self._prompt_sha256,
                config_sha256=self._config_sha256,
                error_code=error_code,
                now_iso=now_iso,
            )
            await self._repo.save_extraction_outcome(fallback_case, fallback_run, updated_job)

    async def _lease_heartbeat_loop(self, job: Job, worker_id: str, stop_ev: asyncio.Event) -> None:
        while not stop_ev.is_set():
            await asyncio.sleep(self._heartbeat_sec)
            if not stop_ev.is_set():
                await self._queue.renew_job_lease(
                    job.job_id, worker_id, job.lease_epoch, self._lease_seconds
                )
