"""Transactional write operations for AsyncPostgresPersistenceAdapter with NOTIFY signals."""

from typing import Any

from psycopg_pool import AsyncConnectionPool

from receiptflow.adapters.outbound.persistence.postgres_sql_inserts import (
    sql_insert_audit,
    sql_insert_decision,
    sql_insert_extraction_run,
    sql_insert_job,
    sql_insert_outbox,
    sql_insert_version,
    sql_update_case,
)
from receiptflow.adapters.outbound.persistence.postgres_v2_mappers import parse_iso_dt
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
from receiptflow.domain.enums import JobStatus


class AsyncPostgresWriteMixin:
    """Atomic ACID mutations emitting PostgreSQL NOTIFY signals upon commit."""

    _pool: AsyncConnectionPool[Any]

    async def create_case_with_job(
        self,
        case: ExpenseCase,
        version: SubmissionVersion,
        job: Job,
        audit_event: AuditEvent | None = None,
    ) -> None:
        """Atomically persist ExpenseCase, v1 SubmissionVersion, Job, plus NOTIFY wakeup."""
        async with self._pool.connection() as conn, conn.transaction(), conn.cursor() as cur:
            await cur.execute(
                """
                INSERT INTO expense_case (
                    expense_case_id, case_code, expense_report_id, submitter_user_id,
                    category_code, purpose, description, current_version_number,
                    processing_status, sync_status, required_approval_tier,
                    claimed_by_user_id, claim_expires_at, idempotency_key,
                    created_at, updated_at
                ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                """,
                (
                    case.expense_case_id,
                    case.case_code,
                    case.expense_report_id,
                    case.submitter_user_id,
                    case.category_code,
                    case.purpose,
                    case.description,
                    case.current_version_number,
                    case.processing_status.value,
                    case.sync_status.value,
                    case.required_approval_tier,
                    case.claimed_by_user_id,
                    parse_iso_dt(case.claim_expires_at) if case.claim_expires_at else None,
                    case.idempotency_key,
                    parse_iso_dt(case.created_at),
                    parse_iso_dt(case.updated_at),
                ),
            )
            await sql_insert_version(cur, version)
            await sql_insert_job(cur, job)
            if audit_event is not None:
                await sql_insert_audit(cur, audit_event)
            await cur.execute("SELECT pg_notify('receiptflow_jobs', %s)", (job.job_id,))

    async def add_version_with_job(
        self,
        updated_case: ExpenseCase,
        new_version: SubmissionVersion,
        job: Job,
        audit_event: AuditEvent | None = None,
    ) -> None:
        """Atomically append resubmitted version, Job, plus NOTIFY wakeup."""
        async with self._pool.connection() as conn, conn.transaction(), conn.cursor() as cur:
            await sql_update_case(cur, updated_case)
            await sql_insert_version(cur, new_version)
            await sql_insert_job(cur, job)
            if audit_event is not None:
                await sql_insert_audit(cur, audit_event)
            await cur.execute("SELECT pg_notify('receiptflow_jobs', %s)", (job.job_id,))

    async def save_extraction_outcome(
        self,
        updated_case: ExpenseCase,
        extraction_run: ExtractionRun,
        job: Job,
        *,
        auto_decision: ReviewDecision | None = None,
        auto_outbox: OutboxEvent | None = None,
    ) -> bool:
        """Persist ExtractionRun verifying job lease_epoch fencing token returning True if won."""
        done_dt = parse_iso_dt(extraction_run.created_at)
        final_status = (
            JobStatus.DEAD_LETTER.value
            if job.job_status == JobStatus.DEAD_LETTER
            else JobStatus.SUCCEEDED.value
        )
        async with self._pool.connection() as conn, conn.transaction(), conn.cursor() as cur:
            fenced = await cur.execute(
                """
                UPDATE job
                SET job_status = %s, locked_until = NULL, locked_by = NULL, updated_at = %s
                WHERE job_id = %s
                  AND lease_epoch = %s
                  AND (locked_by = %s OR %s::text IS NULL)
                """,
                (
                    final_status,
                    done_dt,
                    job.job_id,
                    job.lease_epoch,
                    job.locked_by,
                    job.locked_by,
                ),
            )
            if not fenced.rowcount or fenced.rowcount == 0:
                return False

            await sql_update_case(cur, updated_case)
            await sql_insert_extraction_run(cur, extraction_run)
            if auto_decision is not None:
                await sql_insert_decision(cur, auto_decision)
            if auto_outbox is not None:
                await sql_insert_outbox(cur, auto_outbox)
                await cur.execute(
                    "SELECT pg_notify('receiptflow_outbox', %s)", (auto_outbox.outbox_event_id,)
                )
            return True

    async def update_case_state(
        self,
        updated_case: ExpenseCase,
        audit_event: AuditEvent | None = None,
    ) -> None:
        """Persist soft-lock claim or withdrawal state transition atomically."""
        async with self._pool.connection() as conn, conn.transaction(), conn.cursor() as cur:
            await sql_update_case(cur, updated_case)
            if audit_event is not None:
                await sql_insert_audit(cur, audit_event)

    async def save_review_with_outbox(
        self,
        updated_case: ExpenseCase,
        decision: ReviewDecision,
        outbox_event: OutboxEvent | None,
        audit_event: AuditEvent | None = None,
    ) -> None:
        """Atomically persist ReviewDecision, AuditEvent, plus optional OutboxEvent."""
        async with self._pool.connection() as conn, conn.transaction(), conn.cursor() as cur:
            await sql_update_case(cur, updated_case)
            await sql_insert_decision(cur, decision)
            if audit_event is not None:
                await sql_insert_audit(cur, audit_event)
            if outbox_event is not None:
                await sql_insert_outbox(cur, outbox_event)
                await cur.execute(
                    "SELECT pg_notify('receiptflow_outbox', %s)", (outbox_event.outbox_event_id,)
                )

    async def save_sync_callback(self, updated_case: ExpenseCase, sync_record: SyncRecord) -> None:
        """Idempotently upsert SyncRecord alongside ExpenseCase sync_status."""
        async with self._pool.connection() as conn, conn.transaction(), conn.cursor() as cur:
            await sql_update_case(cur, updated_case)
            await cur.execute(
                """
                INSERT INTO sync_record (
                    sync_record_id, expense_case_id, submission_version_id,
                    idempotency_key, target_system, external_row_ref,
                    sync_status, n8n_execution_id, error_detail, synced_at
                ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                ON CONFLICT (expense_case_id, target_system) DO UPDATE SET
                    submission_version_id = EXCLUDED.submission_version_id,
                    idempotency_key = EXCLUDED.idempotency_key,
                    external_row_ref = EXCLUDED.external_row_ref,
                    sync_status = EXCLUDED.sync_status,
                    n8n_execution_id = EXCLUDED.n8n_execution_id,
                    error_detail = EXCLUDED.error_detail,
                    synced_at = EXCLUDED.synced_at
                """,
                (
                    sync_record.sync_record_id,
                    sync_record.expense_case_id,
                    sync_record.submission_version_id,
                    sync_record.idempotency_key,
                    sync_record.target_system,
                    sync_record.external_row_ref,
                    sync_record.sync_status.value,
                    sync_record.n8n_execution_id,
                    sync_record.error_detail,
                    parse_iso_dt(sync_record.synced_at),
                ),
            )

    async def create_expense_report(self, report: ExpenseReport) -> None:
        """Persist ExpenseReport envelope."""
        async with self._pool.connection() as conn, conn.transaction(), conn.cursor() as cur:
            await cur.execute(
                """
                INSERT INTO expense_report (
                    expense_report_id, report_code, submitter_user_id,
                    title, advance_amount_vnd, report_status, created_at, updated_at
                ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
                """,
                (
                    report.expense_report_id,
                    report.report_code,
                    report.submitter_user_id,
                    report.title,
                    report.advance_amount_vnd,
                    report.report_status,
                    parse_iso_dt(report.created_at),
                    parse_iso_dt(report.updated_at),
                ),
            )
