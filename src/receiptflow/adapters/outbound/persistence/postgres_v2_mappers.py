"""Native PostgreSQL 16 row mappers converting UUID, TIMESTAMPTZ, JSONB, BIT(64) types."""

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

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
from receiptflow.domain.enums import (
    CaseProcessingStatus,
    DecisionType,
    ExtractionRunStatus,
    JobStatus,
    JobType,
    OutboxEventType,
    OutboxStatus,
    RiskFlag,
    SubmissionSourceKind,
    SyncStatus,
)
from receiptflow.domain.identifiers import parse_dhash_64


def to_iso_utc(val: Any) -> str:
    """Format PostgreSQL datetime or string into canonical UTC ISO-8601."""
    if val is None:
        return ""
    if isinstance(val, datetime):
        return val.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    return str(val)


def to_opt_iso(val: Any) -> str | None:
    """Format optional PostgreSQL datetime into UTC ISO-8601 or None."""
    return None if val is None else to_iso_utc(val)


def parse_iso_dt(iso_str: str) -> datetime:
    """Parse ISO-8601 string into timezone-aware UTC datetime."""
    cleaned = iso_str.strip()
    if cleaned.endswith("Z"):
        cleaned = cleaned[:-1] + "+00:00"
    parsed = datetime.fromisoformat(cleaned)
    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)


def bitstring_to_hex16(bit_val: Any) -> str:
    """Convert PostgreSQL BIT(64) string back into 16-char lowercase hex dHash."""
    if bit_val is None:
        return ""
    s = str(bit_val).strip()
    if not s:
        return ""
    return f"{parse_dhash_64(s):016x}"


def map_pg_case(row: dict[str, Any]) -> ExpenseCase:
    """Hydrate ExpenseCase from native PostgreSQL row dictionary."""
    return ExpenseCase(
        expense_case_id=str(row["expense_case_id"]),
        case_code=str(row["case_code"]),
        submitter_user_id=str(row["submitter_user_id"]),
        purpose=str(row["purpose"]),
        description=str(row["description"]),
        current_version_number=int(row["current_version_number"]),
        processing_status=CaseProcessingStatus(str(row["processing_status"])),
        sync_status=SyncStatus(str(row["sync_status"])),
        created_at=to_iso_utc(row["created_at"]),
        updated_at=to_iso_utc(row["updated_at"]),
        expense_report_id=str(row["expense_report_id"]) if row.get("expense_report_id") else None,
        category_code=str(row.get("category_code") or "GENERAL"),
        required_approval_tier=int(row.get("required_approval_tier") or 1),
        claimed_by_user_id=(
            str(row["claimed_by_user_id"]) if row.get("claimed_by_user_id") else None
        ),
        claim_expires_at=to_opt_iso(row.get("claim_expires_at")),
        idempotency_key=row.get("idempotency_key"),
    )


def map_pg_version(row: dict[str, Any]) -> SubmissionVersion:
    """Hydrate SubmissionVersion from native PostgreSQL row dictionary."""
    raw_att = row.get("attachments_json") or []
    return SubmissionVersion(
        submission_version_id=str(row["submission_version_id"]),
        expense_case_id=str(row["expense_case_id"]),
        version_number=int(row["version_number"]),
        storage_key=str(row["storage_key"]),
        mime_type=str(row["mime_type"]),
        file_size_bytes=int(row["file_size_bytes"]),
        image_sha256=str(row["image_sha256"]).strip(),
        image_dhash=bitstring_to_hex16(row.get("image_dhash")),
        sharpness_score=float(row["sharpness_score"]),
        is_duplicate_warning=bool(row["is_duplicate_warning"]),
        submitted_at=to_iso_utc(row["submitted_at"]),
        source_kind=SubmissionSourceKind(str(row.get("source_kind") or "IMAGE")),
        attachments=tuple(str(x) for x in raw_att),
        allow_external_api=bool(row.get("allow_external_api", True)),
        duplicate_of_version_id=(
            str(row["duplicate_of_version_id"]) if row.get("duplicate_of_version_id") else None
        ),
    )


def map_pg_extraction_run(row: dict[str, Any]) -> ExtractionRun:
    """Hydrate ExtractionRun from native PostgreSQL row dictionary."""
    flags_raw = row.get("risk_flags") or []
    cands_raw = row.get("candidate_amounts") or []
    return ExtractionRun(
        extraction_run_id=str(row["extraction_run_id"]),
        submission_version_id=str(row["submission_version_id"]),
        pipeline_code=str(row["pipeline_code"]),
        ocr_model_version=str(row["ocr_model_version"]),
        llm_model_version=str(row["llm_model_version"]),
        prompt_sha256=str(row["prompt_sha256"]).strip(),
        config_sha256=str(row["config_sha256"]).strip(),
        spatial_text=str(row["spatial_text"]),
        seller_raw=row.get("seller_raw"),
        seller_normalized=row.get("seller_normalized"),
        seller_address_raw=row.get("seller_address_raw"),
        seller_address_normalized=row.get("seller_address_normalized"),
        timestamp_raw=row.get("timestamp_raw"),
        timestamp_normalized=row.get("timestamp_normalized"),
        total_cost_raw=row.get("total_cost_raw"),
        total_cost_normalized=(
            Decimal(str(row["total_cost_normalized"]))
            if row.get("total_cost_normalized") is not None
            else None
        ),
        currency=row.get("currency"),
        evidence_map=dict(row.get("evidence_map") or {}),
        risk_flags=tuple(RiskFlag(str(f)) for f in flags_raw),
        ocr_latency_ms=float(row["ocr_latency_ms"]),
        llm_latency_ms=float(row["llm_latency_ms"]),
        total_latency_ms=float(row["total_latency_ms"]),
        estimated_cost_usd=float(row["estimated_cost_usd"]),
        run_status=ExtractionRunStatus(str(row["run_status"])),
        error_code=row.get("error_code"),
        created_at=to_iso_utc(row["created_at"]),
        seller_tax_id=row.get("seller_tax_id"),
        invoice_number=row.get("invoice_number"),
        tax_authority_code=row.get("tax_authority_code"),
        subtotal_amount=(
            Decimal(str(row["subtotal_amount"])) if row.get("subtotal_amount") is not None else None
        ),
        discount_amount=(
            Decimal(str(row["discount_amount"])) if row.get("discount_amount") is not None else None
        ),
        tax_amount=Decimal(str(row["tax_amount"])) if row.get("tax_amount") is not None else None,
        exchange_rate_to_vnd=Decimal(str(row.get("exchange_rate_to_vnd") or "1")),
        base_total_cost_vnd=(
            Decimal(str(row["base_total_cost_vnd"]))
            if row.get("base_total_cost_vnd") is not None
            else None
        ),
        candidate_amounts=tuple(Decimal(str(x)) for x in cands_raw),
        preprocess_latency_ms=float(row.get("preprocess_latency_ms") or 0.0),
        input_tokens=int(row.get("input_tokens") or 0),
        output_tokens=int(row.get("output_tokens") or 0),
    )


def map_pg_decision(row: dict[str, Any]) -> ReviewDecision:
    """Hydrate ReviewDecision from native PostgreSQL row dictionary."""
    return ReviewDecision(
        review_decision_id=str(row["review_decision_id"]),
        submission_version_id=str(row["submission_version_id"]),
        reviewer_user_id=str(row["reviewer_user_id"]) if row.get("reviewer_user_id") else None,
        decision_type=DecisionType(str(row["decision_type"])),
        seller=row.get("seller"),
        seller_address=row.get("seller_address"),
        timestamp=row.get("timestamp"),
        total_cost=Decimal(str(row["total_cost"])) if row.get("total_cost") is not None else None,
        currency=row.get("currency"),
        edited_fields=tuple(str(x) for x in (row.get("edited_fields") or [])),
        change_request_message=row.get("change_request_message"),
        decided_at=to_iso_utc(row["decided_at"]),
        exchange_rate_to_vnd=Decimal(str(row.get("exchange_rate_to_vnd") or "1")),
        base_total_cost_vnd=(
            Decimal(str(row["base_total_cost_vnd"]))
            if row.get("base_total_cost_vnd") is not None
            else None
        ),
        seller_tax_id=row.get("seller_tax_id"),
        invoice_number=row.get("invoice_number"),
        tax_amount=Decimal(str(row["tax_amount"])) if row.get("tax_amount") is not None else None,
    )


def map_pg_job(row: dict[str, Any]) -> Job:
    """Hydrate Job from native PostgreSQL row dictionary."""
    ckpt = row.get("checkpoint_json")
    return Job(
        job_id=str(row["job_id"]),
        job_type=JobType(str(row["job_type"])),
        expense_case_id=str(row["expense_case_id"]),
        submission_version_id=str(row["submission_version_id"]),
        job_status=JobStatus(str(row["job_status"])),
        attempt_count=int(row["attempt_count"]),
        max_attempts=int(row["max_attempts"]),
        available_at=to_iso_utc(row["available_at"]),
        locked_until=to_opt_iso(row.get("locked_until")),
        locked_by=row.get("locked_by"),
        last_error_code=row.get("last_error_code"),
        last_error_message=row.get("last_error_message"),
        created_at=to_iso_utc(row["created_at"]),
        updated_at=to_iso_utc(row["updated_at"]),
        lease_epoch=int(row.get("lease_epoch") or 0),
        checkpoint=dict(ckpt) if isinstance(ckpt, dict) else None,
        trace_parent=row.get("trace_parent"),
    )


def map_pg_outbox(row: dict[str, Any]) -> OutboxEvent:
    """Hydrate OutboxEvent from native PostgreSQL row dictionary."""
    return OutboxEvent(
        outbox_event_id=str(row["outbox_event_id"]),
        event_type=OutboxEventType(str(row["event_type"])),
        expense_case_id=str(row["expense_case_id"]),
        submission_version_id=str(row["submission_version_id"]),
        idempotency_key=str(row["idempotency_key"]),
        payload=dict(row.get("payload") or {}),
        event_status=OutboxStatus(str(row["event_status"])),
        attempt_count=int(row["attempt_count"]),
        max_attempts=int(row["max_attempts"]),
        available_at=to_iso_utc(row["available_at"]),
        locked_until=to_opt_iso(row.get("locked_until")),
        last_error=row.get("last_error"),
        created_at=to_iso_utc(row["created_at"]),
        dispatched_at=to_opt_iso(row.get("dispatched_at")),
        lease_epoch=int(row.get("lease_epoch") or 0),
        locked_by=row.get("locked_by"),
        trace_parent=row.get("trace_parent"),
    )


def map_pg_sync_record(row: dict[str, Any]) -> SyncRecord:
    """Hydrate SyncRecord from native PostgreSQL row dictionary."""
    return SyncRecord(
        sync_record_id=str(row["sync_record_id"]),
        expense_case_id=str(row["expense_case_id"]),
        submission_version_id=str(row["submission_version_id"]),
        idempotency_key=str(row["idempotency_key"]),
        target_system=str(row["target_system"]),
        external_row_ref=row.get("external_row_ref"),
        sync_status=SyncStatus(str(row["sync_status"])),
        n8n_execution_id=row.get("n8n_execution_id"),
        error_detail=row.get("error_detail"),
        synced_at=to_iso_utc(row["synced_at"]),
    )


def map_pg_report(row: dict[str, Any]) -> ExpenseReport:
    """Hydrate ExpenseReport from native PostgreSQL row dictionary."""
    return ExpenseReport(
        expense_report_id=str(row["expense_report_id"]),
        report_code=str(row["report_code"]),
        submitter_user_id=str(row["submitter_user_id"]),
        title=str(row["title"]),
        advance_amount_vnd=Decimal(str(row["advance_amount_vnd"])),
        report_status=str(row["report_status"]),
        created_at=to_iso_utc(row["created_at"]),
        updated_at=to_iso_utc(row["updated_at"]),
    )


def map_pg_audit(row: dict[str, Any]) -> AuditEvent:
    """Hydrate AuditEvent from native PostgreSQL row dictionary."""
    return AuditEvent(
        audit_event_id=str(row["audit_event_id"]),
        expense_case_id=str(row["expense_case_id"]),
        actor_user_id=str(row["actor_user_id"]) if row.get("actor_user_id") else None,
        actor_role=str(row["actor_role"]),
        action_name=str(row["action_name"]),
        metadata=dict(row.get("metadata") or {}),
        occurred_at=to_iso_utc(row["occurred_at"]),
    )
