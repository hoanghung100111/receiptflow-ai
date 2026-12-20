"""Deterministic in-memory fake adapters implementing Hexagonal ports for unit tests."""

import hashlib
from collections.abc import Sequence
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path

from receiptflow.domain.entities import (
    ExpenseCase,
    ExtractionRun,
    Job,
    OutboxEvent,
    ReviewDecision,
    SubmissionVersion,
    SyncRecord,
)
from receiptflow.domain.enums import JobStatus, OutboxStatus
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
from receiptflow.ports.repositories import CaseAggregateSnapshot


class InMemoryPersistenceAdapter:
    """In-memory implementation of CaseRepositoryPort, JobQueuePort, OutboxRepositoryPort."""

    def __init__(self) -> None:
        self.cases: dict[str, ExpenseCase] = {}
        self.versions: dict[str, list[SubmissionVersion]] = {}
        self.runs: dict[str, ExtractionRun] = {}
        self.decisions: dict[str, ReviewDecision] = {}
        self.jobs: dict[str, Job] = {}
        self.outbox: dict[str, OutboxEvent] = {}
        self.sync_records: dict[str, SyncRecord] = {}

    def initialize(self) -> None:
        return None

    def get_case_snapshot(self, expense_case_id: str) -> CaseAggregateSnapshot | None:
        case = self.cases.get(expense_case_id)
        if case is None:
            return None
        ver_list = tuple(
            sorted(self.versions.get(expense_case_id, []), key=lambda v: v.version_number)
        )
        ver_ids = {v.submission_version_id for v in ver_list}
        runs = {vid: r for vid, r in self.runs.items() if vid in ver_ids}
        decs = {vid: d for vid, d in self.decisions.items() if vid in ver_ids}
        syncs = tuple(s for s in self.sync_records.values() if s.expense_case_id == expense_case_id)
        return CaseAggregateSnapshot(
            case=case,
            versions=ver_list,
            extraction_runs=runs,
            review_decisions=decs,
            sync_records=syncs,
        )

    def list_cases(
        self,
        *,
        submitter_user_id: str | None = None,
        processing_status: str | None = None,
        limit: int = 50,
    ) -> tuple[ExpenseCase, ...]:
        items = list(self.cases.values())
        if submitter_user_id is not None:
            items = [c for c in items if c.submitter_user_id == submitter_user_id]
        if processing_status is not None:
            items = [c for c in items if c.processing_status == processing_status]
        items.sort(key=lambda c: c.created_at, reverse=True)
        return tuple(items[:limit])

    def find_version_by_sha256(self, image_sha256: str) -> SubmissionVersion | None:
        for ver_list in self.versions.values():
            for ver in ver_list:
                if ver.image_sha256 == image_sha256:
                    return ver
        return None

    def create_case_with_job(self, case: ExpenseCase, version: SubmissionVersion, job: Job) -> None:
        self.cases[case.expense_case_id] = case
        self.versions[case.expense_case_id] = [version]
        self.jobs[job.job_id] = job

    def add_version_with_job(
        self, updated_case: ExpenseCase, new_version: SubmissionVersion, job: Job
    ) -> None:
        self.cases[updated_case.expense_case_id] = updated_case
        self.versions.setdefault(updated_case.expense_case_id, []).append(new_version)
        self.jobs[job.job_id] = job

    def save_extraction_outcome(
        self, updated_case: ExpenseCase, extraction_run: ExtractionRun, job_id: str
    ) -> None:
        self.cases[updated_case.expense_case_id] = updated_case
        self.runs[extraction_run.submission_version_id] = extraction_run
        existing_job = self.jobs[job_id]
        self.jobs[job_id] = replace(
            existing_job,
            job_status=JobStatus.SUCCEEDED,
            locked_until=None,
            locked_by=None,
            updated_at=extraction_run.created_at,
        )

    def save_review_with_outbox(
        self, updated_case: ExpenseCase, decision: ReviewDecision, outbox_event: OutboxEvent
    ) -> None:
        self.cases[updated_case.expense_case_id] = updated_case
        self.decisions[decision.submission_version_id] = decision
        self.outbox[outbox_event.outbox_event_id] = outbox_event

    def save_sync_callback(self, updated_case: ExpenseCase, sync_record: SyncRecord) -> None:
        self.cases[updated_case.expense_case_id] = updated_case
        self.sync_records[sync_record.idempotency_key] = sync_record

    def claim_next_job(self, worker_id: str, lease_seconds: int, now_iso: str) -> Job | None:
        now_dt = datetime.fromisoformat(now_iso.replace("Z", "+00:00"))
        lease_iso = (now_dt + timedelta(seconds=lease_seconds)).strftime("%Y-%m-%dT%H:%M:%SZ")
        for job_id, job in sorted(self.jobs.items(), key=lambda item: item[1].available_at):
            can_claim_pending = job.job_status == JobStatus.PENDING and job.available_at <= now_iso
            can_reap_running = (
                job.job_status == JobStatus.RUNNING
                and job.locked_until is not None
                and job.locked_until <= now_iso
            )
            if can_claim_pending or can_reap_running:
                claimed = replace(
                    job,
                    job_status=JobStatus.RUNNING,
                    attempt_count=job.attempt_count + 1,
                    locked_until=lease_iso,
                    locked_by=worker_id,
                    updated_at=now_iso,
                )
                self.jobs[job_id] = claimed
                return claimed
        return None

    def mark_case_extracting(self, expense_case_id: str, now_iso: str) -> ExpenseCase:
        updated = self.cases[expense_case_id].mark_extracting(now_iso)
        self.cases[expense_case_id] = updated
        return updated

    def reschedule_or_dead_letter(
        self,
        job: Job,
        *,
        error_code: str,
        error_message: str,
        retryable: bool,
        backoff_seconds: float,
        now_iso: str,
    ) -> Job:
        now_dt = datetime.fromisoformat(now_iso.replace("Z", "+00:00"))
        if retryable and job.attempt_count < job.max_attempts:
            next_iso = (now_dt + timedelta(seconds=backoff_seconds)).strftime("%Y-%m-%dT%H:%M:%SZ")
            updated = replace(
                job,
                job_status=JobStatus.PENDING,
                available_at=next_iso,
                locked_until=None,
                locked_by=None,
                last_error_code=error_code,
                last_error_message=error_message,
                updated_at=now_iso,
            )
        else:
            updated = replace(
                job,
                job_status=JobStatus.DEAD_LETTER,
                locked_until=None,
                locked_by=None,
                last_error_code=error_code,
                last_error_message=error_message,
                updated_at=now_iso,
            )
        self.jobs[job.job_id] = updated
        return updated

    def claim_pending_events(
        self, limit: int, lease_seconds: int, now_iso: str
    ) -> tuple[OutboxEvent, ...]:
        now_dt = datetime.fromisoformat(now_iso.replace("Z", "+00:00"))
        lease_iso = (now_dt + timedelta(seconds=lease_seconds)).strftime("%Y-%m-%dT%H:%M:%SZ")
        claimed: list[OutboxEvent] = []
        for eid, ev in sorted(self.outbox.items(), key=lambda item: item[1].available_at):
            if len(claimed) >= limit:
                break
            lease_free = ev.locked_until is None or ev.locked_until <= now_iso
            if (
                ev.event_status == OutboxStatus.PENDING
                and ev.available_at <= now_iso
                and lease_free
            ):
                updated = replace(
                    ev,
                    attempt_count=ev.attempt_count + 1,
                    locked_until=lease_iso,
                )
                self.outbox[eid] = updated
                claimed.append(updated)
        return tuple(claimed)

    def mark_dispatched(self, outbox_event_id: str, now_iso: str) -> None:
        ev = self.outbox[outbox_event_id]
        self.outbox[outbox_event_id] = replace(
            ev,
            event_status=OutboxStatus.DISPATCHED,
            locked_until=None,
            dispatched_at=now_iso,
        )

    def record_dispatch_failure(
        self,
        event: OutboxEvent,
        *,
        error_message: str,
        backoff_seconds: float,
        now_iso: str,
    ) -> OutboxEvent:
        now_dt = datetime.fromisoformat(now_iso.replace("Z", "+00:00"))
        if event.attempt_count < event.max_attempts:
            next_iso = (now_dt + timedelta(seconds=backoff_seconds)).strftime("%Y-%m-%dT%H:%M:%SZ")
            updated = replace(
                event,
                event_status=OutboxStatus.PENDING,
                available_at=next_iso,
                locked_until=None,
                last_error=error_message,
            )
        else:
            updated = replace(
                event,
                event_status=OutboxStatus.FAILED,
                locked_until=None,
                last_error=error_message,
            )
        self.outbox[event.outbox_event_id] = updated
        return updated

    def list_events_for_case(self, expense_case_id: str) -> Sequence[OutboxEvent]:
        return [e for e in self.outbox.values() if e.expense_case_id == expense_case_id]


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
    """In-memory AutomationWebhookPort fake capturing dispatched events."""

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
