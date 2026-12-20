"""Asynchronous driving port protocols decoupling FastAPI plus async workers from Use Cases."""

from collections.abc import Sequence
from decimal import Decimal
from typing import Protocol

from receiptflow.domain.entities import ExpenseReport, SyncRecord
from receiptflow.domain.value_objects import AuthenticatedActor
from receiptflow.ports.async_repositories import CaseListPage
from receiptflow.ports.driving import ReviewDecisionInput
from receiptflow.ports.repositories import CaseAggregateSnapshot


class AsyncCaseSubmissionDrivingPort(Protocol):
    """Non-blocking driving contract for submitting, claiming, withdrawing, listing cases."""

    async def submit_new_case(
        self,
        *,
        actor: AuthenticatedActor,
        image_bytes: bytes,
        mime_type: str,
        purpose: str,
        description: str,
        category_code: str = "GENERAL",
        expense_report_id: str | None = None,
        idempotency_key: str | None = None,
        allow_external_api: bool = True,
        extra_frames: Sequence[bytes] = (),
    ) -> CaseAggregateSnapshot:
        """Create ExpenseCase v1 plus extraction job."""

    async def resubmit_version(
        self,
        *,
        actor: AuthenticatedActor,
        expense_case_id: str,
        image_bytes: bytes,
        mime_type: str,
        allow_external_api: bool = True,
    ) -> CaseAggregateSnapshot:
        """Upload replacement receipt creating version n+1."""

    async def withdraw_case(
        self, actor: AuthenticatedActor, expense_case_id: str
    ) -> CaseAggregateSnapshot:
        """Allow original submitter to withdraw an undecided ExpenseCase."""

    async def claim_case_for_review(
        self, actor: AuthenticatedActor, expense_case_id: str
    ) -> CaseAggregateSnapshot:
        """Acquire soft-lock review lease preventing duplicate reviewer labor."""

    async def get_case_for_actor(
        self, actor: AuthenticatedActor, expense_case_id: str
    ) -> CaseAggregateSnapshot:
        """Return ExpenseCase snapshot after server-side ownership verification."""

    async def list_cases_page_for_actor(
        self,
        actor: AuthenticatedActor,
        *,
        processing_status: str | None = None,
        expense_report_id: str | None = None,
        cursor: str | None = None,
        limit: int = 50,
    ) -> CaseListPage:
        """List ExpenseCases using keyset cursor pagination."""

    async def create_report(
        self,
        *,
        actor: AuthenticatedActor,
        title: str,
        advance_amount_vnd: Decimal = Decimal("0"),
    ) -> ExpenseReport:
        """Create ExpenseReport trip envelope."""

    async def list_reports_for_actor(
        self, actor: AuthenticatedActor, *, limit: int = 50
    ) -> tuple[ExpenseReport, ...]:
        """List ExpenseReport envelopes visible to caller."""


class AsyncCaseReviewDrivingPort(Protocol):
    """Non-blocking driving contract for recording REVIEWER decisions."""

    async def submit_review(
        self, actor: AuthenticatedActor, payload: ReviewDecisionInput
    ) -> CaseAggregateSnapshot:
        """Persist ReviewDecision, AuditEvent, plus OutboxEvent atomically."""


class AsyncExtractionWorkerDrivingPort(Protocol):
    """Non-blocking driving contract invoked by AsyncExtractionWorker."""

    async def process_next_job(self, worker_id: str) -> bool:
        """Claim plus execute one extraction job if available."""


class AsyncSyncWorkflowDrivingPort(Protocol):
    """Non-blocking driving contract for concurrent outbox dispatch plus webhook callbacks."""

    async def dispatch_pending_outbox(self, worker_id: str, limit: int = 20) -> int:
        """Dispatch pending outbox events concurrently."""

    async def handle_n8n_sync_callback(
        self,
        *,
        expense_case_id: str,
        submission_version_id: str,
        idempotency_key: str,
        succeeded: bool,
        external_row_ref: str | None,
        n8n_execution_id: str | None,
        error_detail: str | None,
    ) -> SyncRecord:
        """Reconcile external Google Sheets synchronization callback."""
