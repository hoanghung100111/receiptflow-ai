"""Row serialization helpers mapping relational tuples onto domain entities."""

import json
from collections.abc import Mapping
from decimal import Decimal
from typing import Any

from receiptflow.domain.entities import (
    ExpenseCase,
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
    SyncStatus,
)


def map_expense_case(row: Mapping[str, Any]) -> ExpenseCase:
    """Deserialize an expense_case row dictionary into ExpenseCase."""
    return ExpenseCase(
        expense_case_id=str(row["expense_case_id"]),
        case_code=str(row["case_code"]),
        submitter_user_id=str(row["submitter_user_id"]),
        purpose=str(row["purpose"]),
        description=str(row["description"]),
        current_version_number=int(row["current_version_number"]),
        processing_status=CaseProcessingStatus(str(row["processing_status"])),
        sync_status=SyncStatus(str(row["sync_status"])),
        created_at=str(row["created_at"]),
        updated_at=str(row["updated_at"]),
    )


def map_submission_version(row: Mapping[str, Any]) -> SubmissionVersion:
    """Deserialize a submission_version row dictionary into SubmissionVersion."""
    return SubmissionVersion(
        submission_version_id=str(row["submission_version_id"]),
        expense_case_id=str(row["expense_case_id"]),
        version_number=int(row["version_number"]),
        storage_key=str(row["storage_key"]),
        mime_type=str(row["mime_type"]),
        file_size_bytes=int(row["file_size_bytes"]),
        image_sha256=str(row["image_sha256"]),
        image_dhash=str(row["image_dhash"]),
        sharpness_score=float(row["sharpness_score"]),
        is_duplicate_warning=bool(row["is_duplicate_warning"]),
        submitted_at=str(row["submitted_at"]),
    )


def map_extraction_run(row: Mapping[str, Any]) -> ExtractionRun:
    """Deserialize an extraction_run row dictionary into ExtractionRun."""
    raw_flags = json.loads(str(row["risk_flags_json"]))
    evidence = json.loads(str(row["evidence_json"]))
    total_norm = row["total_cost_normalized"]
    return ExtractionRun(
        extraction_run_id=str(row["extraction_run_id"]),
        submission_version_id=str(row["submission_version_id"]),
        pipeline_code=str(row["pipeline_code"]),
        ocr_model_version=str(row["ocr_model_version"]),
        llm_model_version=str(row["llm_model_version"]),
        prompt_sha256=str(row["prompt_sha256"]),
        config_sha256=str(row["config_sha256"]),
        spatial_text=str(row["spatial_text"]),
        seller_raw=row["seller_raw"],
        seller_normalized=row["seller_normalized"],
        seller_address_raw=row["seller_address_raw"],
        seller_address_normalized=row["seller_address_normalized"],
        timestamp_raw=row["timestamp_raw"],
        timestamp_normalized=row["timestamp_normalized"],
        total_cost_raw=row["total_cost_raw"],
        total_cost_normalized=Decimal(str(total_norm)) if total_norm is not None else None,
        currency=row["currency"],
        evidence_map=dict(evidence),
        risk_flags=tuple(RiskFlag(str(f)) for f in raw_flags),
        ocr_latency_ms=float(row["ocr_latency_ms"]),
        llm_latency_ms=float(row["llm_latency_ms"]),
        total_latency_ms=float(row["total_latency_ms"]),
        estimated_cost_usd=float(row["estimated_cost_usd"]),
        run_status=ExtractionRunStatus(str(row["run_status"])),
        error_code=row["error_code"],
        created_at=str(row["created_at"]),
    )


def map_review_decision(row: Mapping[str, Any]) -> ReviewDecision:
    """Deserialize a review_decision row dictionary into ReviewDecision."""
    edited = json.loads(str(row["edited_fields_json"]))
    cost_val = row["total_cost"]
    return ReviewDecision(
        review_decision_id=str(row["review_decision_id"]),
        submission_version_id=str(row["submission_version_id"]),
        reviewer_user_id=str(row["reviewer_user_id"]),
        decision_type=DecisionType(str(row["decision_type"])),
        seller=row["seller"],
        seller_address=row["seller_address"],
        timestamp=row["timestamp"],
        total_cost=Decimal(str(cost_val)) if cost_val is not None else None,
        currency=row["currency"],
        edited_fields=tuple(str(item) for item in edited),
        change_request_message=row["change_request_message"],
        decided_at=str(row["decided_at"]),
    )


def map_job(row: Mapping[str, Any]) -> Job:
    """Deserialize a job row dictionary into Job."""
    return Job(
        job_id=str(row["job_id"]),
        job_type=JobType(str(row["job_type"])),
        expense_case_id=str(row["expense_case_id"]),
        submission_version_id=str(row["submission_version_id"]),
        job_status=JobStatus(str(row["job_status"])),
        attempt_count=int(row["attempt_count"]),
        max_attempts=int(row["max_attempts"]),
        available_at=str(row["available_at"]),
        locked_until=row["locked_until"],
        locked_by=row["locked_by"],
        last_error_code=row["last_error_code"],
        last_error_message=row["last_error_message"],
        created_at=str(row["created_at"]),
        updated_at=str(row["updated_at"]),
    )


def map_outbox_event(row: Mapping[str, Any]) -> OutboxEvent:
    """Deserialize an outbox_event row dictionary into OutboxEvent."""
    return OutboxEvent(
        outbox_event_id=str(row["outbox_event_id"]),
        event_type=OutboxEventType(str(row["event_type"])),
        expense_case_id=str(row["expense_case_id"]),
        submission_version_id=str(row["submission_version_id"]),
        idempotency_key=str(row["idempotency_key"]),
        payload=dict(json.loads(str(row["payload_json"]))),
        event_status=OutboxStatus(str(row["event_status"])),
        attempt_count=int(row["attempt_count"]),
        max_attempts=int(row["max_attempts"]),
        available_at=str(row["available_at"]),
        locked_until=row["locked_until"],
        last_error=row["last_error"],
        created_at=str(row["created_at"]),
        dispatched_at=row["dispatched_at"],
    )


def map_sync_record(row: Mapping[str, Any]) -> SyncRecord:
    """Deserialize a sync_record row dictionary into SyncRecord."""
    return SyncRecord(
        sync_record_id=str(row["sync_record_id"]),
        expense_case_id=str(row["expense_case_id"]),
        submission_version_id=str(row["submission_version_id"]),
        idempotency_key=str(row["idempotency_key"]),
        target_system=str(row["target_system"]),
        external_row_ref=row["external_row_ref"],
        sync_status=SyncStatus(str(row["sync_status"])),
        n8n_execution_id=row["n8n_execution_id"],
        error_detail=row["error_detail"],
        synced_at=str(row["synced_at"]),
    )


def extraction_run_params(run: ExtractionRun) -> tuple[Any, ...]:
    """Serialize ExtractionRun into ordered 26-column SQL parameter tuple."""
    return (
        run.extraction_run_id,
        run.submission_version_id,
        run.pipeline_code,
        run.ocr_model_version,
        run.llm_model_version,
        run.prompt_sha256,
        run.config_sha256,
        run.spatial_text,
        run.seller_raw,
        run.seller_normalized,
        run.seller_address_raw,
        run.seller_address_normalized,
        run.timestamp_raw,
        run.timestamp_normalized,
        run.total_cost_raw,
        str(run.total_cost_normalized) if run.total_cost_normalized is not None else None,
        run.currency,
        json.dumps(run.evidence_map, ensure_ascii=False),
        json.dumps([f.value for f in run.risk_flags]),
        run.ocr_latency_ms,
        run.llm_latency_ms,
        run.total_latency_ms,
        run.estimated_cost_usd,
        run.run_status.value,
        run.error_code,
        run.created_at,
    )


def review_decision_params(decision: ReviewDecision) -> tuple[Any, ...]:
    """Serialize ReviewDecision into ordered 12-column SQL parameter tuple."""
    return (
        decision.review_decision_id,
        decision.submission_version_id,
        decision.reviewer_user_id,
        decision.decision_type.value,
        decision.seller,
        decision.seller_address,
        decision.timestamp,
        str(decision.total_cost) if decision.total_cost is not None else None,
        decision.currency,
        json.dumps(list(decision.edited_fields)),
        decision.change_request_message,
        decision.decided_at,
    )


def outbox_event_params(ev: OutboxEvent) -> tuple[Any, ...]:
    """Serialize OutboxEvent into ordered 14-column SQL parameter tuple."""
    return (
        ev.outbox_event_id,
        ev.event_type.value,
        ev.expense_case_id,
        ev.submission_version_id,
        ev.idempotency_key,
        json.dumps(ev.payload, ensure_ascii=False),
        ev.event_status.value,
        ev.attempt_count,
        ev.max_attempts,
        ev.available_at,
        ev.locked_until,
        ev.last_error,
        ev.created_at,
        ev.dispatched_at,
    )


def submission_version_params(
    version: SubmissionVersion, *, bool_as_int: bool = False
) -> tuple[Any, ...]:
    """Serialize SubmissionVersion into ordered 11-column SQL parameter tuple."""
    dup_flag: int | bool = (
        (1 if version.is_duplicate_warning else 0) if bool_as_int else version.is_duplicate_warning
    )
    return (
        version.submission_version_id,
        version.expense_case_id,
        version.version_number,
        version.storage_key,
        version.mime_type,
        version.file_size_bytes,
        version.image_sha256,
        version.image_dhash,
        version.sharpness_score,
        dup_flag,
        version.submitted_at,
    )


def job_params(job: Job) -> tuple[Any, ...]:
    """Serialize Job into ordered 14-column SQL parameter tuple."""
    return (
        job.job_id,
        job.job_type.value,
        job.expense_case_id,
        job.submission_version_id,
        job.job_status.value,
        job.attempt_count,
        job.max_attempts,
        job.available_at,
        job.locked_until,
        job.locked_by,
        job.last_error_code,
        job.last_error_message,
        job.created_at,
        job.updated_at,
    )
