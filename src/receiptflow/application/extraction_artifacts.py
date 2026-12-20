"""Pure artifact builders for STP auto-approval decisions, outbox events, manual fallbacks."""

from decimal import Decimal
from typing import Any

from receiptflow.domain.entities import (
    AuditEvent,
    ExpenseCase,
    ExtractionRun,
    Job,
    OutboxEvent,
    ReviewDecision,
    SubmissionVersion,
)
from receiptflow.domain.enums import (
    DecisionType,
    ExtractionRunStatus,
    JobStatus,
    JobType,
    OutboxEventType,
    OutboxStatus,
    RiskFlag,
)
from receiptflow.domain.identifiers import generate_uuid7
from receiptflow.domain.value_objects import (
    PipelineExecutionOutput,
    StoredReceiptImage,
    VerificationSummary,
)


def build_submission_version(
    *,
    expense_case_id: str,
    version_number: int,
    stored: StoredReceiptImage,
    now_iso: str,
    allow_external_api: bool,
    duplicate_of: SubmissionVersion | None,
) -> SubmissionVersion:
    """Create immutable SubmissionVersion from normalized media metadata."""
    return SubmissionVersion(
        submission_version_id=generate_uuid7(),
        expense_case_id=expense_case_id,
        version_number=version_number,
        storage_key=stored.storage_key,
        mime_type=stored.mime_type,
        file_size_bytes=stored.file_size_bytes,
        image_sha256=stored.image_sha256,
        image_dhash=stored.image_dhash,
        sharpness_score=stored.sharpness_score,
        is_duplicate_warning=duplicate_of is not None,
        submitted_at=now_iso,
        source_kind=stored.source_kind,
        attachments=stored.attachments,
        allow_external_api=allow_external_api,
        duplicate_of_version_id=duplicate_of.submission_version_id if duplicate_of else None,
    )


def build_extraction_job(
    *,
    expense_case_id: str,
    submission_version_id: str,
    max_attempts: int,
    now_iso: str,
    trace_parent: str | None = None,
) -> Job:
    """Create a pending background extraction Job carrying trace context."""
    return Job(
        job_id=generate_uuid7(),
        job_type=JobType.RUN_EXTRACTION,
        expense_case_id=expense_case_id,
        submission_version_id=submission_version_id,
        job_status=JobStatus.PENDING,
        attempt_count=0,
        max_attempts=max_attempts,
        available_at=now_iso,
        locked_until=None,
        locked_by=None,
        last_error_code=None,
        last_error_message=None,
        created_at=now_iso,
        updated_at=now_iso,
        trace_parent=trace_parent,
    )


def build_audit_event(
    *,
    expense_case_id: str,
    actor_user_id: str | None,
    actor_role: str,
    action_name: str,
    metadata: dict[str, Any],
    now_iso: str,
) -> AuditEvent:
    """Create an immutable AuditEvent record."""
    return AuditEvent(
        audit_event_id=generate_uuid7(),
        expense_case_id=expense_case_id,
        actor_user_id=actor_user_id,
        actor_role=actor_role,
        action_name=action_name,
        metadata=metadata,
        occurred_at=now_iso,
    )


def build_succeeded_extraction_run(
    *,
    submission_version_id: str,
    output: PipelineExecutionOutput,
    prompt_sha256: str,
    config_sha256: str,
    seller_norm: str | None,
    addr_norm: str | None,
    ts_norm: str | None,
    amount: Decimal | None,
    currency: str,
    fx_rate: Decimal,
    base_vnd: Decimal | None,
    evidence_map: dict[str, list[dict[str, Any]]],
    all_flags: tuple[RiskFlag, ...],
    verification: VerificationSummary,
    done_iso: str,
) -> ExtractionRun:
    """Assemble auditable SUCCEEDED ExtractionRun from pipeline plus verification outputs."""
    raw = output.raw_extraction
    return ExtractionRun(
        extraction_run_id=generate_uuid7(),
        submission_version_id=submission_version_id,
        pipeline_code=output.pipeline_code,
        ocr_model_version=output.ocr_model_version,
        llm_model_version=output.llm_model_version,
        prompt_sha256=prompt_sha256,
        config_sha256=config_sha256,
        spatial_text=output.spatial_text,
        seller_raw=raw.seller_raw,
        seller_normalized=seller_norm,
        seller_address_raw=raw.seller_address_raw,
        seller_address_normalized=addr_norm,
        timestamp_raw=raw.timestamp_raw,
        timestamp_normalized=ts_norm,
        total_cost_raw=raw.total_cost_raw,
        total_cost_normalized=amount,
        currency=currency,
        evidence_map=evidence_map,
        risk_flags=all_flags,
        ocr_latency_ms=output.ocr_latency_ms,
        llm_latency_ms=output.llm_latency_ms,
        total_latency_ms=output.total_latency_ms,
        estimated_cost_usd=output.estimated_cost_usd,
        run_status=ExtractionRunStatus.SUCCEEDED,
        error_code=None,
        created_at=done_iso,
        seller_tax_id=raw.seller_tax_id_raw,
        invoice_number=raw.invoice_number_raw,
        tax_authority_code=raw.tax_authority_code_raw,
        subtotal_amount=raw.subtotal_amount_raw or verification.subtotal_amount,
        discount_amount=raw.discount_amount_raw or verification.discount_amount,
        tax_amount=raw.tax_amount_raw or verification.tax_amount,
        exchange_rate_to_vnd=fx_rate,
        base_total_cost_vnd=base_vnd,
        candidate_amounts=verification.candidate_amounts,
        input_tokens=output.input_tokens,
        output_tokens=output.output_tokens,
    )


def build_stp_approval_artifacts(
    *,
    approved_case: ExpenseCase,
    version_id: str,
    version_number: int,
    run: ExtractionRun,
    done_iso: str,
    trace_parent: str | None = None,
) -> tuple[ReviewDecision, OutboxEvent]:
    """Build atomic ReviewDecision plus OutboxEvent for Straight-Through Auto-Approval."""
    decision = ReviewDecision(
        review_decision_id=generate_uuid7(),
        submission_version_id=version_id,
        reviewer_user_id=None,
        decision_type=DecisionType.AUTO_APPROVE,
        seller=run.seller_normalized,
        seller_address=run.seller_address_normalized,
        timestamp=run.timestamp_normalized,
        total_cost=run.total_cost_normalized,
        currency=run.currency,
        edited_fields=(),
        change_request_message=None,
        decided_at=done_iso,
        exchange_rate_to_vnd=run.exchange_rate_to_vnd,
        base_total_cost_vnd=run.base_total_cost_vnd,
        seller_tax_id=run.seller_tax_id,
        invoice_number=run.invoice_number,
        tax_amount=run.tax_amount,
    )
    idem_key = f"sheets_sync:{approved_case.expense_case_id}:v{version_number}"
    payload: dict[str, Any] = {
        "expense_case_id": approved_case.expense_case_id,
        "case_code": approved_case.case_code,
        "submission_version_id": version_id,
        "version_number": version_number,
        "submitter_user_id": approved_case.submitter_user_id,
        "purpose": approved_case.purpose,
        "idempotency_key": idem_key,
        "decision_type": DecisionType.AUTO_APPROVE.value,
        "seller": run.seller_normalized,
        "seller_tax_id": run.seller_tax_id,
        "timestamp": run.timestamp_normalized,
        "total_cost": str(run.total_cost_normalized),
        "currency": run.currency,
        "base_total_cost_vnd": str(run.base_total_cost_vnd),
        "decided_at": done_iso,
    }
    outbox = OutboxEvent(
        outbox_event_id=generate_uuid7(),
        event_type=OutboxEventType.CASE_APPROVED_FOR_SYNC,
        expense_case_id=approved_case.expense_case_id,
        submission_version_id=version_id,
        idempotency_key=idem_key,
        payload=payload,
        event_status=OutboxStatus.PENDING,
        attempt_count=0,
        max_attempts=5,
        available_at=done_iso,
        locked_until=None,
        last_error=None,
        created_at=done_iso,
        dispatched_at=None,
        trace_parent=trace_parent,
    )
    return decision, outbox


def build_manual_fallback_run(
    *,
    submission_version_id: str,
    pipeline_code: str,
    prompt_sha256: str,
    config_sha256: str,
    error_code: str,
    now_iso: str,
) -> ExtractionRun:
    """Create FAILED ExtractionRun flagging manual entry after exhausted retries."""
    return ExtractionRun(
        extraction_run_id=generate_uuid7(),
        submission_version_id=submission_version_id,
        pipeline_code=pipeline_code,
        ocr_model_version="unavailable",
        llm_model_version="unavailable",
        prompt_sha256=prompt_sha256,
        config_sha256=config_sha256,
        spatial_text="",
        seller_raw=None,
        seller_normalized=None,
        seller_address_raw=None,
        seller_address_normalized=None,
        timestamp_raw=None,
        timestamp_normalized=None,
        total_cost_raw=None,
        total_cost_normalized=None,
        currency=None,
        evidence_map={},
        risk_flags=(RiskFlag.MANUAL_ENTRY_FALLBACK,),
        ocr_latency_ms=0.0,
        llm_latency_ms=0.0,
        total_latency_ms=0.0,
        estimated_cost_usd=0.0,
        run_status=ExtractionRunStatus.FAILED,
        error_code=error_code,
        created_at=now_iso,
    )


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 Zulu format."""
    from datetime import UTC, datetime

    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
