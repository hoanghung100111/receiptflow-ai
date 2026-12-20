"""Low-level parameterized SQL insert helpers for PostgreSQL 16 entities."""

from datetime import date
from typing import Any

from psycopg import AsyncCursor
from psycopg.types.json import Jsonb

from receiptflow.adapters.outbound.persistence.postgres_v2_mappers import parse_iso_dt
from receiptflow.domain.entities import (
    AuditEvent,
    ExpenseCase,
    ExtractionRun,
    Job,
    OutboxEvent,
    ReviewDecision,
    SubmissionVersion,
)
from receiptflow.domain.identifiers import format_dhash_bitstring


def extract_receipt_date(ts_iso: str | None) -> date | None:
    """Extract ISO calendar date prefix from normalized timestamp string."""
    if not ts_iso or len(ts_iso) < 10:
        return None
    try:
        return date.fromisoformat(ts_iso[:10])
    except ValueError:
        return None


async def sql_update_case(cur: AsyncCursor[Any], c: ExpenseCase) -> None:
    """Execute parameterized UPDATE on expense_case aggregate row."""
    await cur.execute(
        """
        UPDATE expense_case
        SET current_version_number = %s, processing_status = %s, sync_status = %s,
            required_approval_tier = %s, claimed_by_user_id = %s,
            claim_expires_at = %s, updated_at = %s
        WHERE expense_case_id = %s
        """,
        (
            c.current_version_number,
            c.processing_status.value,
            c.sync_status.value,
            c.required_approval_tier,
            c.claimed_by_user_id,
            parse_iso_dt(c.claim_expires_at) if c.claim_expires_at else None,
            parse_iso_dt(c.updated_at),
            c.expense_case_id,
        ),
    )


async def sql_insert_version(cur: AsyncCursor[Any], v: SubmissionVersion) -> None:
    """Execute parameterized INSERT into submission_version with BIT(64) dHash."""
    dhash_bits = format_dhash_bitstring(v.image_dhash) if v.image_dhash.strip() else None
    await cur.execute(
        """
        INSERT INTO submission_version (
            submission_version_id, expense_case_id, version_number, source_kind,
            storage_key, attachments_json, mime_type, file_size_bytes,
            image_sha256, image_dhash, sharpness_score, allow_external_api,
            is_duplicate_warning, duplicate_of_version_id, submitted_at
        ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s::bit(64),%s,%s,%s,%s,%s)
        """,
        (
            v.submission_version_id,
            v.expense_case_id,
            v.version_number,
            v.source_kind.value,
            v.storage_key,
            Jsonb(list(v.attachments)),
            v.mime_type,
            v.file_size_bytes,
            v.image_sha256,
            dhash_bits,
            v.sharpness_score,
            v.allow_external_api,
            v.is_duplicate_warning,
            v.duplicate_of_version_id,
            parse_iso_dt(v.submitted_at),
        ),
    )


async def sql_insert_job(cur: AsyncCursor[Any], j: Job) -> None:
    """Execute parameterized INSERT into job queue table."""
    avail_dt = parse_iso_dt(j.available_at)
    await cur.execute(
        """
        INSERT INTO job (
            job_id, job_type, expense_case_id, submission_version_id,
            job_status, attempt_count, max_attempts, lease_epoch,
            next_poll_at, available_at, locked_until, locked_by,
            checkpoint_json, trace_parent, last_error_code, last_error_message,
            created_at, updated_at
        ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
        """,
        (
            j.job_id,
            j.job_type.value,
            j.expense_case_id,
            j.submission_version_id,
            j.job_status.value,
            j.attempt_count,
            j.max_attempts,
            j.lease_epoch,
            avail_dt,
            avail_dt,
            parse_iso_dt(j.locked_until) if j.locked_until else None,
            j.locked_by,
            Jsonb(j.checkpoint) if j.checkpoint is not None else None,
            j.trace_parent,
            j.last_error_code,
            j.last_error_message,
            parse_iso_dt(j.created_at),
            parse_iso_dt(j.updated_at),
        ),
    )


async def sql_insert_extraction_run(cur: AsyncCursor[Any], r: ExtractionRun) -> None:
    """Execute parameterized INSERT into extraction_run table."""
    await cur.execute(
        """
        INSERT INTO extraction_run (
            extraction_run_id, submission_version_id, pipeline_code,
            ocr_model_version, llm_model_version, prompt_sha256, config_sha256,
            spatial_text, seller_raw, seller_normalized,
            seller_address_raw, seller_address_normalized,
            timestamp_raw, timestamp_normalized, receipt_date,
            total_cost_raw, total_cost_normalized, currency,
            seller_tax_id, invoice_number, tax_authority_code,
            subtotal_amount, discount_amount, tax_amount,
            exchange_rate_to_vnd, base_total_cost_vnd,
            evidence_map, risk_flags, candidate_amounts,
            preprocess_latency_ms, ocr_latency_ms, llm_latency_ms,
            total_latency_ms, input_tokens, output_tokens,
            estimated_cost_usd, run_status, error_code, created_at
        ) VALUES (
            %s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,
            %s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s
        )
        """,
        (
            r.extraction_run_id,
            r.submission_version_id,
            r.pipeline_code,
            r.ocr_model_version,
            r.llm_model_version,
            r.prompt_sha256,
            r.config_sha256,
            r.spatial_text,
            r.seller_raw,
            r.seller_normalized,
            r.seller_address_raw,
            r.seller_address_normalized,
            r.timestamp_raw,
            r.timestamp_normalized,
            extract_receipt_date(r.timestamp_normalized),
            r.total_cost_raw,
            r.total_cost_normalized,
            r.currency,
            r.seller_tax_id,
            r.invoice_number,
            r.tax_authority_code,
            r.subtotal_amount,
            r.discount_amount,
            r.tax_amount,
            r.exchange_rate_to_vnd,
            r.base_total_cost_vnd,
            Jsonb(r.evidence_map),
            Jsonb([f.value for f in r.risk_flags]),
            Jsonb([str(c) for c in r.candidate_amounts]),
            r.preprocess_latency_ms,
            r.ocr_latency_ms,
            r.llm_latency_ms,
            r.total_latency_ms,
            r.input_tokens,
            r.output_tokens,
            r.estimated_cost_usd,
            r.run_status.value,
            r.error_code,
            parse_iso_dt(r.created_at),
        ),
    )


async def sql_insert_decision(cur: AsyncCursor[Any], d: ReviewDecision) -> None:
    """Execute parameterized INSERT into review_decision table."""
    await cur.execute(
        """
        INSERT INTO review_decision (
            review_decision_id, submission_version_id, reviewer_user_id,
            decision_type, seller, seller_address, timestamp,
            total_cost, currency, exchange_rate_to_vnd, base_total_cost_vnd,
            seller_tax_id, invoice_number, tax_amount,
            edited_fields, change_request_message, decided_at
        ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
        """,
        (
            d.review_decision_id,
            d.submission_version_id,
            d.reviewer_user_id,
            d.decision_type.value,
            d.seller,
            d.seller_address,
            d.timestamp,
            d.total_cost,
            d.currency,
            d.exchange_rate_to_vnd,
            d.base_total_cost_vnd,
            d.seller_tax_id,
            d.invoice_number,
            d.tax_amount,
            Jsonb(list(d.edited_fields)),
            d.change_request_message,
            parse_iso_dt(d.decided_at),
        ),
    )


async def sql_insert_outbox(cur: AsyncCursor[Any], o: OutboxEvent) -> None:
    """Execute parameterized INSERT into outbox_event table."""
    avail_dt = parse_iso_dt(o.available_at)
    await cur.execute(
        """
        INSERT INTO outbox_event (
            outbox_event_id, event_type, expense_case_id, submission_version_id,
            idempotency_key, payload, event_status, attempt_count, max_attempts,
            lease_epoch, next_poll_at, available_at, locked_until, locked_by,
            trace_parent, last_error, created_at, dispatched_at
        ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
        """,
        (
            o.outbox_event_id,
            o.event_type.value,
            o.expense_case_id,
            o.submission_version_id,
            o.idempotency_key,
            Jsonb(o.payload),
            o.event_status.value,
            o.attempt_count,
            o.max_attempts,
            o.lease_epoch,
            avail_dt,
            avail_dt,
            parse_iso_dt(o.locked_until) if o.locked_until else None,
            o.locked_by,
            o.trace_parent,
            o.last_error,
            parse_iso_dt(o.created_at),
            parse_iso_dt(o.dispatched_at) if o.dispatched_at else None,
        ),
    )


async def sql_insert_audit(cur: AsyncCursor[Any], a: AuditEvent) -> None:
    """Execute parameterized INSERT into audit_event table."""
    await cur.execute(
        """
        INSERT INTO audit_event (
            audit_event_id, expense_case_id, actor_user_id,
            actor_role, action_name, metadata, occurred_at
        ) VALUES (%s,%s,%s,%s,%s,%s,%s)
        """,
        (
            a.audit_event_id,
            a.expense_case_id,
            a.actor_user_id,
            a.actor_role,
            a.action_name,
            Jsonb(a.metadata),
            parse_iso_dt(a.occurred_at),
        ),
    )
