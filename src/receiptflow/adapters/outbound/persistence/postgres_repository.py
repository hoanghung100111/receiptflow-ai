"""PostgreSQL aggregate repository implementing CaseRepositoryPort for staging or production."""

from pathlib import Path
from typing import Any

from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from receiptflow.adapters.outbound.persistence.postgres_queue_ops import PostgresQueueOutboxMixin
from receiptflow.adapters.outbound.persistence.row_mappers import (
    extraction_run_params,
    job_params,
    map_expense_case,
    map_extraction_run,
    map_review_decision,
    map_submission_version,
    map_sync_record,
    outbox_event_params,
    review_decision_params,
    submission_version_params,
)
from receiptflow.domain.entities import (
    ExpenseCase,
    ExtractionRun,
    Job,
    OutboxEvent,
    ReviewDecision,
    SubmissionVersion,
    SyncRecord,
)
from receiptflow.domain.enums import JobStatus
from receiptflow.ports.repositories import CaseAggregateSnapshot


class PostgresPersistenceAdapter(PostgresQueueOutboxMixin):
    """Implements CaseRepositoryPort, JobQueuePort, OutboxRepositoryPort over PostgreSQL."""

    def __init__(
        self,
        dsn: str,
        schema_path: Path,
        *,
        min_size: int = 1,
        max_size: int = 10,
        timeout_seconds: float = 5.0,
    ) -> None:
        self._schema_path = schema_path
        self._pool: ConnectionPool[Any] = ConnectionPool(
            conninfo=dsn,
            min_size=min_size,
            max_size=max_size,
            timeout=timeout_seconds,
            kwargs={"row_factory": dict_row},
            open=False,
        )

    def initialize(self) -> None:
        """Open connection pool applying idempotent PostgreSQL DDL."""
        self._pool.open(wait=True)
        ddl = self._schema_path.read_text(encoding="utf-8")
        with self._pool.connection() as conn, conn.cursor() as cur:
            cur.execute(ddl)
            conn.commit()

    def close(self) -> None:
        """Close underlying psycopg connection pool gracefully."""
        self._pool.close()

    def get_case_snapshot(self, expense_case_id: str) -> CaseAggregateSnapshot | None:
        """Load complete ExpenseCase aggregate projection."""
        with self._pool.connection() as conn, conn.cursor() as cur:
            case_row = cur.execute(
                "SELECT * FROM expense_case WHERE expense_case_id = %s", (expense_case_id,)
            ).fetchone()
            if case_row is None:
                return None
            ver_rows = cur.execute(
                "SELECT * FROM submission_version WHERE expense_case_id = %s "
                "ORDER BY version_number ASC",
                (expense_case_id,),
            ).fetchall()
            versions = tuple(map_submission_version(r) for r in ver_rows)
            ver_ids = [v.submission_version_id for v in versions]

            runs: dict[str, ExtractionRun] = {}
            decisions: dict[str, ReviewDecision] = {}
            if ver_ids:
                for r in cur.execute(
                    "SELECT * FROM extraction_run WHERE submission_version_id = ANY(%s)",
                    (ver_ids,),
                ).fetchall():
                    mr = map_extraction_run(r)
                    runs[mr.submission_version_id] = mr
                for d in cur.execute(
                    "SELECT * FROM review_decision WHERE submission_version_id = ANY(%s)",
                    (ver_ids,),
                ).fetchall():
                    md = map_review_decision(d)
                    decisions[md.submission_version_id] = md

            sync_rows = cur.execute(
                "SELECT * FROM sync_record WHERE expense_case_id = %s ORDER BY synced_at ASC",
                (expense_case_id,),
            ).fetchall()
            return CaseAggregateSnapshot(
                case=map_expense_case(case_row),
                versions=versions,
                extraction_runs=runs,
                review_decisions=decisions,
                sync_records=tuple(map_sync_record(s) for s in sync_rows),
            )

    def list_cases(
        self,
        *,
        submitter_user_id: str | None = None,
        processing_status: str | None = None,
        limit: int = 50,
    ) -> tuple[ExpenseCase, ...]:
        """List ExpenseCase summaries filtered by owner or status."""
        clauses: list[str] = []
        params: list[Any] = []
        if submitter_user_id is not None:
            clauses.append("submitter_user_id = %s")
            params.append(submitter_user_id)
        if processing_status is not None:
            clauses.append("processing_status = %s")
            params.append(processing_status)
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(limit)
        with self._pool.connection() as conn, conn.cursor() as cur:
            rows = cur.execute(
                f"SELECT * FROM expense_case {where_sql} ORDER BY created_at DESC LIMIT %s",
                params,
            ).fetchall()
            return tuple(map_expense_case(r) for r in rows)

    def find_version_by_sha256(self, image_sha256: str) -> SubmissionVersion | None:
        """Lookup existing SubmissionVersion by exact SHA-256 digest."""
        with self._pool.connection() as conn, conn.cursor() as cur:
            row = cur.execute(
                "SELECT * FROM submission_version WHERE image_sha256 = %s LIMIT 1",
                (image_sha256,),
            ).fetchone()
            return map_submission_version(row) if row is not None else None

    def create_case_with_job(self, case: ExpenseCase, version: SubmissionVersion, job: Job) -> None:
        """Atomically insert initial ExpenseCase, SubmissionVersion, plus Job."""
        with self._pool.connection() as conn, conn.transaction(), conn.cursor() as cur:
            cur.execute(
                "INSERT INTO expense_case VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                (
                    case.expense_case_id,
                    case.case_code,
                    case.submitter_user_id,
                    case.purpose,
                    case.description,
                    case.current_version_number,
                    case.processing_status.value,
                    case.sync_status.value,
                    case.created_at,
                    case.updated_at,
                ),
            )
            cur.execute(
                "INSERT INTO submission_version VALUES (" + ",".join(["%s"] * 11) + ")",
                submission_version_params(version),
            )
            cur.execute(
                "INSERT INTO job VALUES (" + ",".join(["%s"] * 14) + ")",
                job_params(job),
            )

    def add_version_with_job(
        self, updated_case: ExpenseCase, new_version: SubmissionVersion, job: Job
    ) -> None:
        """Atomically append resubmitted SubmissionVersion plus Job."""
        with self._pool.connection() as conn, conn.transaction(), conn.cursor() as cur:
            cur.execute(
                "UPDATE expense_case SET current_version_number = %s, processing_status = %s, "
                "sync_status = %s, updated_at = %s WHERE expense_case_id = %s",
                (
                    updated_case.current_version_number,
                    updated_case.processing_status.value,
                    updated_case.sync_status.value,
                    updated_case.updated_at,
                    updated_case.expense_case_id,
                ),
            )
            cur.execute(
                "INSERT INTO submission_version VALUES (" + ",".join(["%s"] * 11) + ")",
                submission_version_params(new_version),
            )
            cur.execute(
                "INSERT INTO job VALUES (" + ",".join(["%s"] * 14) + ")",
                job_params(job),
            )

    def save_extraction_outcome(
        self, updated_case: ExpenseCase, extraction_run: ExtractionRun, job_id: str
    ) -> None:
        """Atomically store ExtractionRun while completing claimed Job."""
        with self._pool.connection() as conn, conn.transaction(), conn.cursor() as cur:
            cur.execute(
                "UPDATE expense_case SET processing_status = %s, updated_at = %s "
                "WHERE expense_case_id = %s",
                (
                    updated_case.processing_status.value,
                    updated_case.updated_at,
                    updated_case.expense_case_id,
                ),
            )
            cur.execute(
                "INSERT INTO extraction_run VALUES (" + ",".join(["%s"] * 26) + ")",
                extraction_run_params(extraction_run),
            )
            cur.execute(
                "UPDATE job SET job_status = %s, locked_until = NULL, locked_by = NULL, "
                "updated_at = %s WHERE job_id = %s",
                (JobStatus.SUCCEEDED.value, extraction_run.created_at, job_id),
            )

    def save_review_with_outbox(
        self, updated_case: ExpenseCase, decision: ReviewDecision, outbox_event: OutboxEvent
    ) -> None:
        """Atomically persist ReviewDecision plus OutboxEvent."""
        with self._pool.connection() as conn, conn.transaction(), conn.cursor() as cur:
            cur.execute(
                "UPDATE expense_case SET processing_status = %s, sync_status = %s, "
                "updated_at = %s WHERE expense_case_id = %s",
                (
                    updated_case.processing_status.value,
                    updated_case.sync_status.value,
                    updated_case.updated_at,
                    updated_case.expense_case_id,
                ),
            )
            cur.execute(
                "INSERT INTO review_decision VALUES (" + ",".join(["%s"] * 12) + ")",
                review_decision_params(decision),
            )
            cur.execute(
                "INSERT INTO outbox_event VALUES (" + ",".join(["%s"] * 14) + ")",
                outbox_event_params(outbox_event),
            )

    def save_sync_callback(self, updated_case: ExpenseCase, sync_record: SyncRecord) -> None:
        """Idempotently upsert SyncRecord alongside ExpenseCase sync_status."""
        with self._pool.connection() as conn, conn.transaction(), conn.cursor() as cur:
            cur.execute(
                "UPDATE expense_case SET sync_status = %s, updated_at = %s "
                "WHERE expense_case_id = %s",
                (
                    updated_case.sync_status.value,
                    updated_case.updated_at,
                    updated_case.expense_case_id,
                ),
            )
            cur.execute(
                "INSERT INTO sync_record VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) "
                "ON CONFLICT (idempotency_key) DO UPDATE SET "
                "external_row_ref = EXCLUDED.external_row_ref, sync_status = EXCLUDED.sync_status, "
                "n8n_execution_id = EXCLUDED.n8n_execution_id, "
                "error_detail = EXCLUDED.error_detail, synced_at = EXCLUDED.synced_at",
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
                    sync_record.synced_at,
                ),
            )
