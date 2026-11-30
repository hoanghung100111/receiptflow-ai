"""Enumerations defining canonical ReceiptFlow AI ubiquitous language states."""

from enum import StrEnum


class UserRole(StrEnum):
    """Supported actor roles interacting with expense cases."""

    SUBMITTER = "SUBMITTER"
    REVIEWER = "REVIEWER"


class CaseProcessingStatus(StrEnum):
    """Lifecycle states tracking receipt extraction through human review."""

    SUBMITTED = "SUBMITTED"
    EXTRACTING = "EXTRACTING"
    READY_FOR_REVIEW = "READY_FOR_REVIEW"
    CHANGES_REQUESTED = "CHANGES_REQUESTED"
    APPROVED = "APPROVED"
    EXTRACTION_FAILED = "EXTRACTION_FAILED"


class SyncStatus(StrEnum):
    """Downstream Google Sheets synchronization states decoupled from approval."""

    NOT_APPLICABLE = "NOT_APPLICABLE"
    PENDING_SYNC = "PENDING_SYNC"
    SYNCED = "SYNCED"
    SYNC_FAILED = "SYNC_FAILED"


class DecisionType(StrEnum):
    """Human reviewer actions taken on a submission version."""

    APPROVE = "APPROVE"
    REQUEST_CHANGES = "REQUEST_CHANGES"


class ExtractionRunStatus(StrEnum):
    """Outcome state of an automated AI extraction attempt."""

    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"


class JobType(StrEnum):
    """Background worker task categories."""

    RUN_EXTRACTION = "RUN_EXTRACTION"


class JobStatus(StrEnum):
    """Queue execution states for background extraction jobs."""

    PENDING = "PENDING"
    RUNNING = "RUNNING"
    SUCCEEDED = "SUCCEEDED"
    DEAD_LETTER = "DEAD_LETTER"


class OutboxEventType(StrEnum):
    """Domain events published atomically to n8n workflows."""

    CASE_APPROVED_FOR_SYNC = "CASE_APPROVED_FOR_SYNC"
    CHANGE_REQUEST_CONFIRMED = "CHANGE_REQUEST_CONFIRMED"


class OutboxStatus(StrEnum):
    """Delivery states of transactional outbox records."""

    PENDING = "PENDING"
    DISPATCHED = "DISPATCHED"
    FAILED = "FAILED"


class RiskFlag(StrEnum):
    """Verification alerts surfaced to reviewers during receipt inspection."""

    MISSING_SELLER = "MISSING_SELLER"
    MISSING_TIMESTAMP = "MISSING_TIMESTAMP"
    MISSING_TOTAL_COST = "MISSING_TOTAL_COST"
    AMBIGUOUS_AMOUNT = "AMBIGUOUS_AMOUNT"
    ARITHMETIC_MISMATCH = "ARITHMETIC_MISMATCH"
    LOW_IMAGE_CLARITY = "LOW_IMAGE_CLARITY"
    DUPLICATE_IMAGE = "DUPLICATE_IMAGE"
    MANUAL_ENTRY_FALLBACK = "MANUAL_ENTRY_FALLBACK"
