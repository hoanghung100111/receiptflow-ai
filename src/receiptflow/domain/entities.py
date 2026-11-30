"""Core domain entities enforcing ReceiptFlow AI business state machines."""

from dataclasses import dataclass, replace
from decimal import Decimal
from typing import Any

from receiptflow.domain.enums import (
    CaseProcessingStatus,
    DecisionType,
    ExtractionRunStatus,
    JobStatus,
    JobType,
    OutboxEventType,
    OutboxStatus,
    RiskFlag,
    SyncStatus,
)
from receiptflow.domain.exceptions import InvalidStateTransitionError


@dataclass(frozen=True)
class ExpenseCase:
    """Aggregate root tracking an employee expense submission across versions."""

    expense_case_id: str
    case_code: str
    submitter_user_id: str
    purpose: str
    description: str
    current_version_number: int
    processing_status: CaseProcessingStatus
    sync_status: SyncStatus
    created_at: str
    updated_at: str

    @classmethod
    def create_new(
        cls,
        *,
        expense_case_id: str,
        case_code: str,
        submitter_user_id: str,
        purpose: str,
        description: str,
        now_iso: str,
    ) -> "ExpenseCase":
        """Create a freshly submitted ExpenseCase at version 1."""
        return cls(
            expense_case_id=expense_case_id,
            case_code=case_code,
            submitter_user_id=submitter_user_id,
            purpose=purpose.strip(),
            description=description.strip(),
            current_version_number=1,
            processing_status=CaseProcessingStatus.SUBMITTED,
            sync_status=SyncStatus.NOT_APPLICABLE,
            created_at=now_iso,
            updated_at=now_iso,
        )

    def mark_extracting(self, now_iso: str) -> "ExpenseCase":
        """Transition case into active background extraction."""
        if self.processing_status not in (
            CaseProcessingStatus.SUBMITTED,
            CaseProcessingStatus.EXTRACTING,
        ):
            raise InvalidStateTransitionError(
                f"Cannot start extraction from status {self.processing_status}"
            )
        return replace(
            self,
            processing_status=CaseProcessingStatus.EXTRACTING,
            updated_at=now_iso,
        )

    def mark_ready_for_review(self, now_iso: str) -> "ExpenseCase":
        """Transition case to human review queue."""
        if self.processing_status not in (
            CaseProcessingStatus.SUBMITTED,
            CaseProcessingStatus.EXTRACTING,
            CaseProcessingStatus.EXTRACTION_FAILED,
        ):
            raise InvalidStateTransitionError(
                f"Cannot enter review from status {self.processing_status}"
            )
        return replace(
            self,
            processing_status=CaseProcessingStatus.READY_FOR_REVIEW,
            updated_at=now_iso,
        )

    def mark_extraction_failed_with_manual_fallback(self, now_iso: str) -> "ExpenseCase":
        """Allow manual entry review after automated Cloud AI retries exhaust."""
        if self.processing_status not in (
            CaseProcessingStatus.SUBMITTED,
            CaseProcessingStatus.EXTRACTING,
        ):
            raise InvalidStateTransitionError(
                f"Cannot fail extraction from status {self.processing_status}"
            )
        return replace(
            self,
            processing_status=CaseProcessingStatus.READY_FOR_REVIEW,
            updated_at=now_iso,
        )

    def apply_review_decision(self, decision_type: DecisionType, now_iso: str) -> "ExpenseCase":
        """Apply human reviewer approval or change request while decoupling sync status."""
        if self.processing_status != CaseProcessingStatus.READY_FOR_REVIEW:
            raise InvalidStateTransitionError(
                f"Case must be READY_FOR_REVIEW before review, got {self.processing_status}"
            )
        if decision_type == DecisionType.APPROVE:
            return replace(
                self,
                processing_status=CaseProcessingStatus.APPROVED,
                sync_status=SyncStatus.PENDING_SYNC,
                updated_at=now_iso,
            )
        return replace(
            self,
            processing_status=CaseProcessingStatus.CHANGES_REQUESTED,
            sync_status=SyncStatus.NOT_APPLICABLE,
            updated_at=now_iso,
        )

    def register_resubmission(self, now_iso: str) -> "ExpenseCase":
        """Increment submission version when submitter uploads a replacement receipt."""
        if self.processing_status != CaseProcessingStatus.CHANGES_REQUESTED:
            raise InvalidStateTransitionError(
                f"Resubmission allowed only in CHANGES_REQUESTED, got {self.processing_status}"
            )
        return replace(
            self,
            current_version_number=self.current_version_number + 1,
            processing_status=CaseProcessingStatus.SUBMITTED,
            sync_status=SyncStatus.NOT_APPLICABLE,
            updated_at=now_iso,
        )

    def apply_sync_outcome(self, outcome: SyncStatus, now_iso: str) -> "ExpenseCase":
        """Update downstream Google Sheets sync state without altering APPROVED status."""
        if self.processing_status != CaseProcessingStatus.APPROVED:
            raise InvalidStateTransitionError("Sync outcome applies only to APPROVED cases")
        return replace(self, sync_status=outcome, updated_at=now_iso)


@dataclass(frozen=True)
class SubmissionVersion:
    """Immutable snapshot of one receipt image uploaded for an ExpenseCase."""

    submission_version_id: str
    expense_case_id: str
    version_number: int
    storage_key: str
    mime_type: str
    file_size_bytes: int
    image_sha256: str
    image_dhash: str
    sharpness_score: float
    is_duplicate_warning: bool
    submitted_at: str


@dataclass(frozen=True)
class ExtractionRun:
    """Auditable AI extraction record linked to a specific SubmissionVersion."""

    extraction_run_id: str
    submission_version_id: str
    pipeline_code: str
    ocr_model_version: str
    llm_model_version: str
    prompt_sha256: str
    config_sha256: str
    spatial_text: str
    seller_raw: str | None
    seller_normalized: str | None
    seller_address_raw: str | None
    seller_address_normalized: str | None
    timestamp_raw: str | None
    timestamp_normalized: str | None
    total_cost_raw: str | None
    total_cost_normalized: Decimal | None
    currency: str | None
    evidence_map: dict[str, list[dict[str, Any]]]
    risk_flags: tuple[RiskFlag, ...]
    ocr_latency_ms: float
    llm_latency_ms: float
    total_latency_ms: float
    estimated_cost_usd: float
    run_status: ExtractionRunStatus
    error_code: str | None
    created_at: str


@dataclass(frozen=True)
class ReviewDecision:
    """Reviewer decision capturing corrected fields or change request feedback."""

    review_decision_id: str
    submission_version_id: str
    reviewer_user_id: str
    decision_type: DecisionType
    seller: str | None
    seller_address: str | None
    timestamp: str | None
    total_cost: Decimal | None
    currency: str | None
    edited_fields: tuple[str, ...]
    change_request_message: str | None
    decided_at: str


@dataclass(frozen=True)
class Job:
    """Background extraction work item managed in relational queue."""

    job_id: str
    job_type: JobType
    expense_case_id: str
    submission_version_id: str
    job_status: JobStatus
    attempt_count: int
    max_attempts: int
    available_at: str
    locked_until: str | None
    locked_by: str | None
    last_error_code: str | None
    last_error_message: str | None
    created_at: str
    updated_at: str


@dataclass(frozen=True)
class OutboxEvent:
    """Transactional outbox message awaiting delivery to n8n."""

    outbox_event_id: str
    event_type: OutboxEventType
    expense_case_id: str
    submission_version_id: str
    idempotency_key: str
    payload: dict[str, Any]
    event_status: OutboxStatus
    attempt_count: int
    max_attempts: int
    available_at: str
    locked_until: str | None
    last_error: str | None
    created_at: str
    dispatched_at: str | None


@dataclass(frozen=True)
class SyncRecord:
    """Idempotent Google Sheets synchronization audit record."""

    sync_record_id: str
    expense_case_id: str
    submission_version_id: str
    idempotency_key: str
    target_system: str
    external_row_ref: str | None
    sync_status: SyncStatus
    n8n_execution_id: str | None
    error_detail: str | None
    synced_at: str
