"""Asynchronous repository, fenced job queue, transactional outbox port protocols."""

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Protocol

from receiptflow.domain.entities import (
    AuditEvent,
    ExpenseCase,
    ExpenseReport,
    ExtractionRun,
    Job,
    OutboxEvent,
    ReviewDecision,
    SubmissionVersion,
    SyncRecord,
)
from receiptflow.ports.repositories import CaseAggregateSnapshot


@dataclass(frozen=True)
class CaseListPage:
    """Cursor-paginated page of ExpenseCase summaries."""

    items: tuple[ExpenseCase, ...]
    next_cursor: str | None


@dataclass(frozen=True)
class ClaimedJobBundle:
    """Atomic bundle combining claimed Job, SubmissionVersion, ExpenseCase."""

    job: Job
    version: SubmissionVersion
    case: ExpenseCase


class AsyncCaseRepositoryPort(Protocol):
    """Non-blocking persistence contract for ExpenseCase aggregates on PostgreSQL 16."""

    async def initialize(self) -> None:
        """Open pool applying versioned migrations safely under advisory lock."""

    async def close(self) -> None:
        """Drain underlying database pool connections gracefully."""

    async def ping_ready(self) -> bool:
        """Execute lightweight readiness query verifying database reachability."""

    async def get_case_snapshot(self, expense_case_id: str) -> CaseAggregateSnapshot | None:
        """Load full ExpenseCase aggregate projection."""

    async def get_case_by_idempotency_key(
        self, submitter_user_id: str, idempotency_key: str
    ) -> CaseAggregateSnapshot | None:
        """Lookup existing submission created under caller Idempotency-Key."""

    async def list_cases_page(
        self,
        *,
        submitter_user_id: str | None = None,
        processing_status: str | None = None,
        expense_report_id: str | None = None,
        cursor: str | None = None,
        limit: int = 50,
    ) -> CaseListPage:
        """List ExpenseCase summaries using keyset cursor pagination."""

    async def find_version_by_sha256(self, image_sha256: str) -> SubmissionVersion | None:
        """Lookup SubmissionVersion matching exact SHA-256 digest."""

    async def find_visual_duplicate_dhash(
        self,
        dhash_hex: str,
        *,
        max_hamming: int = 5,
        exclude_case_id: str | None = None,
    ) -> SubmissionVersion | None:
        """Find visually similar receipt via 4-bucket Multi-Index Hashing plus bit_count."""

    async def has_semantic_duplicate(
        self,
        *,
        expense_case_id: str,
        seller_normalized: str | None,
        receipt_date_iso: str | None,
        total_cost: Decimal | None,
        seller_tax_id: str | None = None,
        invoice_number: str | None = None,
    ) -> bool:
        """Check whether another ExpenseCase shares identical tax-invoice or receipt tuple."""

    async def create_case_with_job(
        self,
        case: ExpenseCase,
        version: SubmissionVersion,
        job: Job,
        audit_event: AuditEvent | None = None,
    ) -> None:
        """Atomically persist ExpenseCase, v1 SubmissionVersion, Job, plus NOTIFY wakeup."""

    async def add_version_with_job(
        self,
        updated_case: ExpenseCase,
        new_version: SubmissionVersion,
        job: Job,
        audit_event: AuditEvent | None = None,
    ) -> None:
        """Atomically append resubmitted version, Job, plus NOTIFY wakeup."""

    async def save_extraction_outcome(
        self,
        updated_case: ExpenseCase,
        extraction_run: ExtractionRun,
        job: Job,
        *,
        auto_decision: ReviewDecision | None = None,
        auto_outbox: OutboxEvent | None = None,
    ) -> bool:
        """Persist ExtractionRun verifying job lease_epoch fencing token returning True if won."""

    async def update_case_state(
        self,
        updated_case: ExpenseCase,
        audit_event: AuditEvent | None = None,
    ) -> None:
        """Persist soft-lock claim or withdrawal state transition atomically."""

    async def save_review_with_outbox(
        self,
        updated_case: ExpenseCase,
        decision: ReviewDecision,
        outbox_event: OutboxEvent | None,
        audit_event: AuditEvent | None = None,
    ) -> None:
        """Atomically persist ReviewDecision, AuditEvent, plus optional OutboxEvent."""

    async def save_sync_callback(
        self,
        updated_case: ExpenseCase,
        sync_record: SyncRecord,
    ) -> None:
        """Idempotently upsert SyncRecord alongside ExpenseCase sync_status."""

    async def create_expense_report(self, report: ExpenseReport) -> None:
        """Persist ExpenseReport envelope."""

    async def list_expense_reports(
        self, *, submitter_user_id: str | None = None, limit: int = 50
    ) -> tuple[ExpenseReport, ...]:
        """List ExpenseReport envelopes visible to actor."""

    async def list_audit_events(self, expense_case_id: str) -> tuple[AuditEvent, ...]:
        """Return chronological audit trail entries for an ExpenseCase."""

    async def get_spend_summary(self) -> dict[str, Any]:
        """Return single-query aggregated spend metrics without N+1 case fetches."""


class AsyncJobQueuePort(Protocol):
    """Fenced asynchronous PostgreSQL job queue supporting step checkpoints plus LISTEN."""

    async def claim_next_job_bundle(
        self, worker_id: str, lease_seconds: int, now_iso: str
    ) -> ClaimedJobBundle | None:
        """Atomically claim next job incrementing lease_epoch while joining case metadata."""

    async def renew_job_lease(
        self, job_id: str, worker_id: str, lease_epoch: int, lease_seconds: int
    ) -> bool:
        """Extend active job lease verifying worker ownership plus fencing epoch."""

    async def save_job_checkpoint(
        self,
        job_id: str,
        worker_id: str,
        lease_epoch: int,
        checkpoint: dict[str, Any],
        lease_seconds: int,
    ) -> bool:
        """Persist intermediate OCR step checkpoint while extending lease."""

    async def reschedule_or_dead_letter(
        self,
        job: Job,
        *,
        error_code: str,
        error_message: str,
        retryable: bool,
        backoff_seconds: float,
        now_iso: str,
    ) -> Job:
        """Reschedule failed job or move to DEAD_LETTER verifying lease_epoch."""

    async def list_recent_jobs(self, *, limit: int = 50) -> tuple[Job, ...]:
        """Return most recent extraction jobs ordered newest first for Ops console."""

    async def wait_for_job_signal(self, timeout_seconds: float) -> None:
        """Await PostgreSQL LISTEN notification or fallback poll timeout."""


class AsyncOutboxRepositoryPort(Protocol):
    """Asynchronous transactional outbox queue supporting LISTEN wakeup."""

    async def claim_pending_events(
        self, worker_id: str, limit: int, lease_seconds: int, now_iso: str
    ) -> tuple[OutboxEvent, ...]:
        """Atomically claim pending outbox events incrementing lease_epoch."""

    async def mark_dispatched(
        self,
        outbox_event_id: str,
        now_iso: str,
        *,
        updated_case: ExpenseCase | None = None,
        sync_record: SyncRecord | None = None,
    ) -> None:
        """Mark outbox event DISPATCHED optionally recording direct sink outcome atomically."""

    async def record_dispatch_failure(
        self,
        event: OutboxEvent,
        *,
        error_message: str,
        backoff_seconds: float,
        now_iso: str,
    ) -> OutboxEvent:
        """Schedule outbox retry or mark FAILED when max_attempts is reached."""

    async def list_events_for_case(self, expense_case_id: str) -> Sequence[OutboxEvent]:
        """Return outbox events associated with an ExpenseCase."""

    async def list_recent_outbox_events(self, *, limit: int = 50) -> tuple[OutboxEvent, ...]:
        """Return most recent outbox events ordered newest first for Ops console."""

    async def requeue_outbox_event(self, outbox_event_id: str) -> bool:
        """Reset a FAILED or stuck outbox event back to PENDING for immediate replay."""

    async def wait_for_outbox_signal(self, timeout_seconds: float) -> None:
        """Await PostgreSQL LISTEN notification on outbox channel or timeout."""
