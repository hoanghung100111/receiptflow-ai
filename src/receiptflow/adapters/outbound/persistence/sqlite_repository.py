"""SQLite aggregate repository implementing CaseRepositoryPort for local development."""

import sqlite3
import threading
from pathlib import Path
from typing import Any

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
from receiptflow.adapters.outbound.persistence.sqlite_queue_ops import SqliteQueueOutboxMixin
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


class SqlitePersistenceAdapter(SqliteQueueOutboxMixin):
    """Implements CaseRepositoryPort, JobQueuePort, OutboxRepositoryPort over SQLite."""

    def __init__(self, db_path: Path, schema_path: Path, timeout_seconds: float = 5.0) -> None:
        self._db_path = db_path
        self._schema_path = schema_path
        self._timeout = timeout_seconds
        self._lock = threading.Lock()

    def initialize(self) -> None:
        """Create parent directory executing externalized SQLite DDL script."""
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        ddl = self._schema_path.read_text(encoding="utf-8")
        with self._lock, self._connect() as conn:
            conn.executescript(ddl)

    def get_case_snapshot(self, expense_case_id: str) -> CaseAggregateSnapshot | None:
        """Load full ExpenseCase aggregate snapshot."""
        with self._lock, self._connect() as conn:
            case_row = conn.execute(
                "SELECT * FROM expense_case WHERE expense_case_id = ?", (expense_case_id,)
            ).fetchone()
            if case_row is None:
                return None
            ver_rows = conn.execute(
                "SELECT * FROM submission_version WHERE expense_case_id = ? "
                "ORDER BY version_number ASC",
                (expense_case_id,),
            ).fetchall()
            versions = tuple(map_submission_version(dict(r)) for r in ver_rows)
            ver_ids = [v.submission_version_id for v in versions]

            runs: dict[str, ExtractionRun] = {}
            decisions: dict[str, ReviewDecision] = {}
            if ver_ids:
                ph = ",".join("?" for _ in ver_ids)
                for r in conn.execute(
                    f"SELECT * FROM extraction_run WHERE submission_version_id IN ({ph})",
                    ver_ids,
                ).fetchall():
                    mr = map_extraction_run(dict(r))
                    runs[mr.submission_version_id] = mr
                for d in conn.execute(
                    f"SELECT * FROM review_decision WHERE submission_version_id IN ({ph})",
                    ver_ids,
                ).fetchall():
                    md = map_review_decision(dict(d))
                    decisions[md.submission_version_id] = md

            sync_rows = conn.execute(
                "SELECT * FROM sync_record WHERE expense_case_id = ? ORDER BY synced_at ASC",
                (expense_case_id,),
            ).fetchall()
            return CaseAggregateSnapshot(
                case=map_expense_case(dict(case_row)),
                versions=versions,
                extraction_runs=runs,
                review_decisions=decisions,
                sync_records=tuple(map_sync_record(dict(s)) for s in sync_rows),
            )

    def list_cases(
        self,
        *,
        submitter_user_id: str | None = None,
        processing_status: str | None = None,
        limit: int = 50,
    ) -> tuple[ExpenseCase, ...]:
        """List ExpenseCase summaries ordered newest first."""
        clauses: list[str] = []
        params: list[Any] = []
        if submitter_user_id is not None:
            clauses.append("submitter_user_id = ?")
            params.append(submitter_user_id)
        if processing_status is not None:
            clauses.append("processing_status = ?")
            params.append(processing_status)
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(limit)
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                f"SELECT * FROM expense_case {where_sql} ORDER BY created_at DESC LIMIT ?",
                params,
            ).fetchall()
            return tuple(map_expense_case(dict(r)) for r in rows)

    def find_version_by_sha256(self, image_sha256: str) -> SubmissionVersion | None:
        """Find first matching SubmissionVersion by SHA-256 digest."""
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM submission_version WHERE image_sha256 = ? LIMIT 1",
                (image_sha256,),
            ).fetchone()
            return map_submission_version(dict(row)) if row is not None else None

    def create_case_with_job(self, case: ExpenseCase, version: SubmissionVersion, job: Job) -> None:
        """Insert ExpenseCase, SubmissionVersion v1, plus Job inside one transaction."""
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT INTO expense_case VALUES (?,?,?,?,?,?,?,?,?,?)",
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
            conn.execute(
                "INSERT INTO submission_version VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                submission_version_params(version, bool_as_int=True),
            )
            conn.execute("INSERT INTO job VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)", job_params(job))

    def add_version_with_job(
        self, updated_case: ExpenseCase, new_version: SubmissionVersion, job: Job
    ) -> None:
        """Update ExpenseCase version counter inserting new SubmissionVersion plus Job."""
        with self._lock, self._connect() as conn:
            conn.execute(
                "UPDATE expense_case SET current_version_number = ?, processing_status = ?, "
                "sync_status = ?, updated_at = ? WHERE expense_case_id = ?",
                (
                    updated_case.current_version_number,
                    updated_case.processing_status.value,
                    updated_case.sync_status.value,
                    updated_case.updated_at,
                    updated_case.expense_case_id,
                ),
            )
            conn.execute(
                "INSERT INTO submission_version VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                submission_version_params(new_version, bool_as_int=True),
            )
            conn.execute("INSERT INTO job VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)", job_params(job))

    def save_extraction_outcome(
        self, updated_case: ExpenseCase, extraction_run: ExtractionRun, job_id: str
    ) -> None:
        """Persist ExtractionRun marking job SUCCEEDED inside one transaction."""
        with self._lock, self._connect() as conn:
            conn.execute(
                "UPDATE expense_case SET processing_status = ?, updated_at = ? "
                "WHERE expense_case_id = ?",
                (
                    updated_case.processing_status.value,
                    updated_case.updated_at,
                    updated_case.expense_case_id,
                ),
            )
            conn.execute(
                "INSERT OR REPLACE INTO extraction_run VALUES (" + ",".join(["?"] * 26) + ")",
                extraction_run_params(extraction_run),
            )
            conn.execute(
                "UPDATE job SET job_status = ?, locked_until = NULL, locked_by = NULL, "
                "updated_at = ? WHERE job_id = ?",
                (JobStatus.SUCCEEDED.value, extraction_run.created_at, job_id),
            )

    def save_review_with_outbox(
        self, updated_case: ExpenseCase, decision: ReviewDecision, outbox_event: OutboxEvent
    ) -> None:
        """Atomically commit ReviewDecision alongside OutboxEvent."""
        with self._lock, self._connect() as conn:
            conn.execute(
                "UPDATE expense_case SET processing_status = ?, sync_status = ?, updated_at = ? "
                "WHERE expense_case_id = ?",
                (
                    updated_case.processing_status.value,
                    updated_case.sync_status.value,
                    updated_case.updated_at,
                    updated_case.expense_case_id,
                ),
            )
            conn.execute(
                "INSERT INTO review_decision VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                review_decision_params(decision),
            )
            conn.execute(
                "INSERT INTO outbox_event VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                outbox_event_params(outbox_event),
            )

    def save_sync_callback(self, updated_case: ExpenseCase, sync_record: SyncRecord) -> None:
        """Idempotently upsert SyncRecord by idempotency_key."""
        with self._lock, self._connect() as conn:
            conn.execute(
                "UPDATE expense_case SET sync_status = ?, updated_at = ? WHERE expense_case_id = ?",
                (
                    updated_case.sync_status.value,
                    updated_case.updated_at,
                    updated_case.expense_case_id,
                ),
            )
            conn.execute(
                "INSERT INTO sync_record VALUES (?,?,?,?,?,?,?,?,?,?) "
                "ON CONFLICT(idempotency_key) DO UPDATE SET "
                "external_row_ref = excluded.external_row_ref, sync_status = excluded.sync_status, "
                "n8n_execution_id = excluded.n8n_execution_id, "
                "error_detail = excluded.error_detail, synced_at = excluded.synced_at",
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

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._db_path, timeout=self._timeout)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn
