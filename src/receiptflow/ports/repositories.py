"""Repository, job queue, transactional outbox protocols."""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

from receiptflow.domain.entities import (
    ExpenseCase,
    ExtractionRun,
    Job,
    OutboxEvent,
    ReviewDecision,
    SubmissionVersion,
    SyncRecord,
)


@dataclass(frozen=True)
class CaseAggregateSnapshot:
    """Read-model projection bundling an ExpenseCase with its full version history."""

    case: ExpenseCase
    versions: tuple[SubmissionVersion, ...]
    extraction_runs: dict[str, ExtractionRun]
    review_decisions: dict[str, ReviewDecision]
    sync_records: tuple[SyncRecord, ...]


class CaseRepositoryPort(Protocol):
    """Atomic persistence contract for ExpenseCase aggregates."""

    def initialize(self) -> None:
        """Ensure underlying schema tables plus indexes exist."""

    def get_case_snapshot(self, expense_case_id: str) -> CaseAggregateSnapshot | None:
        """Load full ExpenseCase aggregate history by identifier."""

    def list_cases(
        self,
        *,
        submitter_user_id: str | None = None,
        processing_status: str | None = None,
        limit: int = 50,
    ) -> tuple[ExpenseCase, ...]:
        """List ExpenseCase summaries filtered by owner or status."""

    def find_version_by_sha256(self, image_sha256: str) -> SubmissionVersion | None:
        """Return an existing SubmissionVersion matching exact SHA-256 digest if any."""

    def create_case_with_job(
        self,
        case: ExpenseCase,
        version: SubmissionVersion,
        job: Job,
    ) -> None:
        """Atomically persist initial ExpenseCase, version 1, plus extraction job."""

    def add_version_with_job(
        self,
        updated_case: ExpenseCase,
        new_version: SubmissionVersion,
        job: Job,
    ) -> None:
        """Atomically persist resubmitted version, updated case status, plus new job."""

    def save_extraction_outcome(
        self,
        updated_case: ExpenseCase,
        extraction_run: ExtractionRun,
        job_id: str,
    ) -> None:
        """Atomically store completed or fallback ExtractionRun while completing job."""

    def save_review_with_outbox(
        self,
        updated_case: ExpenseCase,
        decision: ReviewDecision,
        outbox_event: OutboxEvent,
    ) -> None:
        """Atomically persist ReviewDecision, updated case state, plus OutboxEvent."""

    def save_sync_callback(
        self,
        updated_case: ExpenseCase,
        sync_record: SyncRecord,
    ) -> None:
        """Idempotently upsert SyncRecord alongside ExpenseCase sync_status."""


class JobQueuePort(Protocol):
    """Relational background job queue contract supporting lease recovery."""

    def claim_next_job(self, worker_id: str, lease_seconds: int, now_iso: str) -> Job | None:
        """Atomically claim one available or expired-lease extraction job."""

    def mark_case_extracting(self, expense_case_id: str, now_iso: str) -> ExpenseCase:
        """Transition claimed case into EXTRACTING state returning updated entity."""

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
        """Increment job attempt count scheduling retry or marking DEAD_LETTER."""


class OutboxRepositoryPort(Protocol):
    """Transactional outbox queue contract for reliable n8n webhook delivery."""

    def claim_pending_events(
        self, limit: int, lease_seconds: int, now_iso: str
    ) -> tuple[OutboxEvent, ...]:
        """Claim pending or lease-expired outbox events for webhook dispatch."""

    def mark_dispatched(self, outbox_event_id: str, now_iso: str) -> None:
        """Record successful delivery to n8n."""

    def record_dispatch_failure(
        self,
        event: OutboxEvent,
        *,
        error_message: str,
        backoff_seconds: float,
        now_iso: str,
    ) -> OutboxEvent:
        """Schedule outbox retry or mark FAILED when max_attempts is reached."""

    def list_events_for_case(self, expense_case_id: str) -> Sequence[OutboxEvent]:
        """Return outbox events associated with an ExpenseCase."""
