"""Core ExpenseCase aggregate root enforcing ReceiptFlow AI lifecycle invariants."""

from dataclasses import dataclass, replace

from receiptflow.domain.enums import (
    CaseProcessingStatus,
    DecisionType,
    SubmissionSourceKind,
    SyncStatus,
)
from receiptflow.domain.exceptions import (
    AuthorizationError,
    ConflictDomainError,
    InvalidStateTransitionError,
)
from receiptflow.domain.workflow_entities import (
    AuditEvent,
    ExpenseReport,
    ExtractionRun,
    Job,
    OutboxEvent,
    ReviewDecision,
    SyncRecord,
)

__all__ = [
    "AuditEvent",
    "ExpenseCase",
    "ExpenseReport",
    "ExtractionRun",
    "Job",
    "OutboxEvent",
    "ReviewDecision",
    "SubmissionVersion",
    "SyncRecord",
]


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
    expense_report_id: str | None = None
    category_code: str = "GENERAL"
    required_approval_tier: int = 1
    claimed_by_user_id: str | None = None
    claim_expires_at: str | None = None
    idempotency_key: str | None = None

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
        expense_report_id: str | None = None,
        category_code: str = "GENERAL",
        idempotency_key: str | None = None,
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
            expense_report_id=expense_report_id,
            category_code=category_code.strip() or "GENERAL",
            idempotency_key=idempotency_key,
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
        return replace(self, processing_status=CaseProcessingStatus.EXTRACTING, updated_at=now_iso)

    def mark_ready_for_review(self, now_iso: str, *, approval_tier: int = 1) -> "ExpenseCase":
        """Transition case into human review queue with computed escalation tier."""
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
            required_approval_tier=max(1, min(2, approval_tier)),
            updated_at=now_iso,
        )

    def apply_auto_approval(self, now_iso: str) -> "ExpenseCase":
        """Straight-through auto-approve low-risk compliant ExpenseCase."""
        if self.processing_status not in (
            CaseProcessingStatus.SUBMITTED,
            CaseProcessingStatus.EXTRACTING,
        ):
            raise InvalidStateTransitionError(
                f"Cannot auto-approve from status {self.processing_status}"
            )
        return replace(
            self,
            processing_status=CaseProcessingStatus.APPROVED,
            sync_status=SyncStatus.PENDING_SYNC,
            claimed_by_user_id=None,
            claim_expires_at=None,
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

    def claim_for_review(
        self,
        reviewer_user_id: str,
        now_iso: str,
        expires_iso: str,
        *,
        force: bool = False,
    ) -> "ExpenseCase":
        """Acquire soft-lock review lease preventing duplicate reviewer labor."""
        if self.processing_status != CaseProcessingStatus.READY_FOR_REVIEW:
            raise InvalidStateTransitionError(
                f"Only READY_FOR_REVIEW cases may be claimed, got {self.processing_status}"
            )
        if reviewer_user_id == self.submitter_user_id:
            raise AuthorizationError("Four-eyes policy forbids claiming own submitted ExpenseCase")
        has_active_foreign_lock = (
            self.claimed_by_user_id is not None
            and self.claimed_by_user_id != reviewer_user_id
            and self.claim_expires_at is not None
            and self.claim_expires_at > now_iso
        )
        if has_active_foreign_lock and not force:
            raise ConflictDomainError(
                f"ExpenseCase is actively claimed by reviewer '{self.claimed_by_user_id}'"
            )
        return replace(
            self,
            claimed_by_user_id=reviewer_user_id,
            claim_expires_at=expires_iso,
            updated_at=now_iso,
        )

    def apply_review_decision(self, decision_type: DecisionType, now_iso: str) -> "ExpenseCase":
        """Apply human reviewer approval, change request, or permanent rejection."""
        if self.processing_status != CaseProcessingStatus.READY_FOR_REVIEW:
            raise InvalidStateTransitionError(
                f"Case must be READY_FOR_REVIEW before review, got {self.processing_status}"
            )
        if decision_type in (DecisionType.APPROVE, DecisionType.AUTO_APPROVE):
            target_status = CaseProcessingStatus.APPROVED
            target_sync = SyncStatus.PENDING_SYNC
        elif decision_type == DecisionType.REJECT:
            target_status = CaseProcessingStatus.REJECTED
            target_sync = SyncStatus.NOT_APPLICABLE
        else:
            target_status = CaseProcessingStatus.CHANGES_REQUESTED
            target_sync = SyncStatus.NOT_APPLICABLE
        return replace(
            self,
            processing_status=target_status,
            sync_status=target_sync,
            claimed_by_user_id=None,
            claim_expires_at=None,
            updated_at=now_iso,
        )

    def withdraw(self, actor_user_id: str, now_iso: str) -> "ExpenseCase":
        """Allow original submitter to withdraw an undecided ExpenseCase."""
        if actor_user_id != self.submitter_user_id:
            raise AuthorizationError("Only the original submitter may withdraw an ExpenseCase")
        if self.processing_status not in (
            CaseProcessingStatus.SUBMITTED,
            CaseProcessingStatus.READY_FOR_REVIEW,
            CaseProcessingStatus.CHANGES_REQUESTED,
        ):
            raise InvalidStateTransitionError(
                f"Cannot withdraw ExpenseCase from status {self.processing_status}"
            )
        return replace(
            self,
            processing_status=CaseProcessingStatus.WITHDRAWN,
            sync_status=SyncStatus.NOT_APPLICABLE,
            claimed_by_user_id=None,
            claim_expires_at=None,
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
            claimed_by_user_id=None,
            claim_expires_at=None,
            updated_at=now_iso,
        )

    def apply_sync_outcome(self, outcome: SyncStatus, now_iso: str) -> "ExpenseCase":
        """Update downstream sync state without mutating APPROVED processing state."""
        if self.processing_status != CaseProcessingStatus.APPROVED:
            raise InvalidStateTransitionError("Sync outcome applies only to APPROVED cases")
        return replace(self, sync_status=outcome, updated_at=now_iso)


@dataclass(frozen=True)
class SubmissionVersion:
    """Immutable snapshot of receipt media uploaded for an ExpenseCase."""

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
    source_kind: SubmissionSourceKind = SubmissionSourceKind.IMAGE
    attachments: tuple[str, ...] = ()
    allow_external_api: bool = True
    duplicate_of_version_id: str | None = None
