"""Enumerations defining canonical ReceiptFlow AI ubiquitous language states."""

from enum import StrEnum


class UserRole(StrEnum):
    """Supported actor roles interacting with expense cases."""

    SUBMITTER = "SUBMITTER"
    REVIEWER = "REVIEWER"
    ADMIN = "ADMIN"


class CaseProcessingStatus(StrEnum):
    """Lifecycle states tracking receipt extraction through review decisions."""

    SUBMITTED = "SUBMITTED"
    EXTRACTING = "EXTRACTING"
    READY_FOR_REVIEW = "READY_FOR_REVIEW"
    CHANGES_REQUESTED = "CHANGES_REQUESTED"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    WITHDRAWN = "WITHDRAWN"
    EXTRACTION_FAILED = "EXTRACTION_FAILED"


class SyncStatus(StrEnum):
    """Downstream accounting synchronization states decoupled from approval."""

    NOT_APPLICABLE = "NOT_APPLICABLE"
    PENDING_SYNC = "PENDING_SYNC"
    SYNCED = "SYNCED"
    SYNC_FAILED = "SYNC_FAILED"


class DecisionType(StrEnum):
    """Reviewer or policy actions recorded on a submission version."""

    APPROVE = "APPROVE"
    AUTO_APPROVE = "AUTO_APPROVE"
    REQUEST_CHANGES = "REQUEST_CHANGES"
    REJECT = "REJECT"


class SubmissionSourceKind(StrEnum):
    """Supported document media formats ingested into SubmissionVersion."""

    IMAGE = "IMAGE"
    MULTI_IMAGE = "MULTI_IMAGE"
    PDF = "PDF"
    EINVOICE_XML = "EINVOICE_XML"


class ExtractionRunStatus(StrEnum):
    """Outcome state of an automated extraction attempt."""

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
    """Domain events published atomically to external sinks."""

    CASE_APPROVED_FOR_SYNC = "CASE_APPROVED_FOR_SYNC"
    CHANGE_REQUEST_CONFIRMED = "CHANGE_REQUEST_CONFIRMED"
    CASE_REJECTED_NOTIFICATION = "CASE_REJECTED_NOTIFICATION"


class OutboxStatus(StrEnum):
    """Delivery states of transactional outbox records."""

    PENDING = "PENDING"
    RUNNING = "RUNNING"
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
    DUPLICATE_VISUAL_DHASH = "DUPLICATE_VISUAL_DHASH"
    DUPLICATE_SEMANTIC_RECEIPT = "DUPLICATE_SEMANTIC_RECEIPT"
    SUSPICIOUS_VND_SCALE = "SUSPICIOUS_VND_SCALE"
    POLICY_LIMIT_EXCEEDED = "POLICY_LIMIT_EXCEEDED"
    OVER_APPROVED_BUDGET = "OVER_APPROVED_BUDGET"
    MANUAL_ENTRY_FALLBACK = "MANUAL_ENTRY_FALLBACK"
