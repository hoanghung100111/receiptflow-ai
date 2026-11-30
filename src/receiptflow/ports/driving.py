"""Driving port protocols decoupling inbound HTTP/Worker adapters from Use Cases."""

from dataclasses import dataclass
from decimal import Decimal
from typing import Protocol

from receiptflow.domain.entities import ExpenseCase, SyncRecord
from receiptflow.domain.enums import DecisionType
from receiptflow.domain.value_objects import AuthenticatedActor
from receiptflow.ports.repositories import CaseAggregateSnapshot


@dataclass(frozen=True)
class ReviewDecisionInput:
    """Inbound DTO carrying reviewer decision fields across driving boundary."""

    expense_case_id: str
    submission_version_id: str
    decision_type: DecisionType
    seller: str | None = None
    seller_address: str | None = None
    timestamp: str | None = None
    total_cost: Decimal | None = None
    currency: str | None = None
    change_request_message: str | None = None


class CaseSubmissionDrivingPort(Protocol):
    """Driving contract for submitting, resubmitting, querying ExpenseCases."""

    def submit_new_case(
        self,
        *,
        actor: AuthenticatedActor,
        image_bytes: bytes,
        mime_type: str,
        purpose: str,
        description: str,
    ) -> CaseAggregateSnapshot:
        """Create ExpenseCase v1 plus background extraction job."""

    def resubmit_version(
        self,
        *,
        actor: AuthenticatedActor,
        expense_case_id: str,
        image_bytes: bytes,
        mime_type: str,
    ) -> CaseAggregateSnapshot:
        """Upload replacement receipt creating version n+1."""

    def get_case_for_actor(
        self, actor: AuthenticatedActor, expense_case_id: str
    ) -> CaseAggregateSnapshot:
        """Return ExpenseCase snapshot after verifying object-level ownership."""

    def list_cases_for_actor(
        self,
        actor: AuthenticatedActor,
        *,
        processing_status: str | None = None,
        limit: int = 50,
    ) -> tuple[ExpenseCase, ...]:
        """List ExpenseCases visible to caller."""


class CaseReviewDrivingPort(Protocol):
    """Driving contract for recording human REVIEWER decisions."""

    def review_from_input(
        self, actor: AuthenticatedActor, payload: ReviewDecisionInput
    ) -> CaseAggregateSnapshot:
        """Persist ReviewDecision atomically alongside OutboxEvent."""


class SyncWorkflowDrivingPort(Protocol):
    """Driving contract for outbox dispatch plus inbound n8n callbacks."""

    def dispatch_pending_outbox(self, limit: int = 20) -> int:
        """Dispatch pending outbox events to n8n."""

    def handle_n8n_sync_callback(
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
        """Reconcile Google Sheets synchronization callback."""


class ExtractionWorkerDrivingPort(Protocol):
    """Driving contract invoked by background worker loop."""

    def process_next_job(self, worker_id: str) -> bool:
        """Claim and execute one extraction job if available."""
