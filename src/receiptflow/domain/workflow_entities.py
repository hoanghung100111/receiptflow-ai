"""Immutable workflow records covering extraction runs, reviews, queues, syncs, audits."""

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from receiptflow.domain.enums import (
    DecisionType,
    ExtractionRunStatus,
    JobStatus,
    JobType,
    OutboxEventType,
    OutboxStatus,
    RiskFlag,
    SyncStatus,
)


@dataclass(frozen=True)
class ExpenseReport:
    """Trip or settlement period envelope grouping related ExpenseCase items."""

    expense_report_id: str
    report_code: str
    submitter_user_id: str
    title: str
    advance_amount_vnd: Decimal
    report_status: str
    created_at: str
    updated_at: str


@dataclass(frozen=True)
class AuditEvent:
    """Immutable append-only audit trail entry linked to an ExpenseCase."""

    audit_event_id: str
    expense_case_id: str
    actor_user_id: str | None
    actor_role: str
    action_name: str
    metadata: dict[str, Any]
    occurred_at: str


@dataclass(frozen=True)
class ExtractionRun:
    """Auditable extraction record linked to a specific SubmissionVersion."""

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
    seller_tax_id: str | None = None
    invoice_number: str | None = None
    tax_authority_code: str | None = None
    subtotal_amount: Decimal | None = None
    discount_amount: Decimal | None = None
    tax_amount: Decimal | None = None
    exchange_rate_to_vnd: Decimal = Decimal("1")
    base_total_cost_vnd: Decimal | None = None
    candidate_amounts: tuple[Decimal, ...] = ()
    preprocess_latency_ms: float = 0.0
    input_tokens: int = 0
    output_tokens: int = 0


@dataclass(frozen=True)
class ReviewDecision:
    """Reviewer or policy decision capturing final fields plus review note."""

    review_decision_id: str
    submission_version_id: str
    reviewer_user_id: str | None
    decision_type: DecisionType
    seller: str | None
    seller_address: str | None
    timestamp: str | None
    total_cost: Decimal | None
    currency: str | None
    edited_fields: tuple[str, ...]
    change_request_message: str | None
    decided_at: str
    exchange_rate_to_vnd: Decimal = Decimal("1")
    base_total_cost_vnd: Decimal | None = None
    seller_tax_id: str | None = None
    invoice_number: str | None = None
    tax_amount: Decimal | None = None


@dataclass(frozen=True)
class Job:
    """Background extraction work item with fencing epoch plus step checkpoint."""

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
    lease_epoch: int = 0
    checkpoint: dict[str, Any] | None = None
    trace_parent: str | None = None


@dataclass(frozen=True)
class OutboxEvent:
    """Transactional outbox message awaiting delivery to accounting sinks."""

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
    lease_epoch: int = 0
    locked_by: str | None = None
    trace_parent: str | None = None


@dataclass(frozen=True)
class SyncRecord:
    """Idempotent external accounting synchronization audit record."""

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
