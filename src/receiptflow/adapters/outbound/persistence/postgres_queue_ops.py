"""PostgreSQL SKIP LOCKED background job queue plus transactional outbox operations."""

from collections.abc import Sequence
from dataclasses import replace
from typing import Any

from psycopg_pool import ConnectionPool

from receiptflow.adapters.outbound.persistence.row_mappers import (
    map_expense_case,
    map_job,
    map_outbox_event,
)
from receiptflow.adapters.outbound.persistence.sqlite_queue_ops import add_iso_seconds
from receiptflow.domain.entities import ExpenseCase, Job, OutboxEvent
from receiptflow.domain.enums import JobStatus, OutboxStatus


class PostgresQueueOutboxMixin:
    """Implements JobQueuePort plus OutboxRepositoryPort over PostgreSQL pools."""

    _pool: ConnectionPool[Any]

    def claim_next_job(self, worker_id: str, lease_seconds: int, now_iso: str) -> Job | None:
        """Atomically claim one job via PostgreSQL FOR UPDATE SKIP LOCKED."""
        lease_iso = add_iso_seconds(now_iso, lease_seconds)
        with self._pool.connection() as conn, conn.transaction(), conn.cursor() as cur:
            row = cur.execute(
                "SELECT * FROM job WHERE (job_status = 'PENDING' AND available_at <= %s) "
                "OR (job_status = 'RUNNING' AND locked_until IS NOT NULL AND locked_until <= %s) "
                "ORDER BY available_at ASC FOR UPDATE SKIP LOCKED LIMIT 1",
                (now_iso, now_iso),
            ).fetchone()
            if row is None:
                return None
            existing = map_job(row)
            claimed = replace(
                existing,
                job_status=JobStatus.RUNNING,
                attempt_count=existing.attempt_count + 1,
                locked_until=lease_iso,
                locked_by=worker_id,
                updated_at=now_iso,
            )
            cur.execute(
                "UPDATE job SET job_status = %s, attempt_count = %s, locked_until = %s, "
                "locked_by = %s, updated_at = %s WHERE job_id = %s",
                (
                    claimed.job_status.value,
                    claimed.attempt_count,
                    claimed.locked_until,
                    claimed.locked_by,
                    claimed.updated_at,
                    claimed.job_id,
                ),
            )
            return claimed

    def mark_case_extracting(self, expense_case_id: str, now_iso: str) -> ExpenseCase:
        """Transition ExpenseCase into EXTRACTING."""
        with self._pool.connection() as conn, conn.transaction(), conn.cursor() as cur:
            row = cur.execute(
                "SELECT * FROM expense_case WHERE expense_case_id = %s FOR UPDATE",
                (expense_case_id,),
            ).fetchone()
            assert row is not None
            updated = map_expense_case(row).mark_extracting(now_iso)
            cur.execute(
                "UPDATE expense_case SET processing_status = %s, updated_at = %s "
                "WHERE expense_case_id = %s",
                (updated.processing_status.value, updated.updated_at, expense_case_id),
            )
            return updated

    def reschedule_or_dead_letter(
        self,
        job: Job,
        *,
        error_code: str,
        error_message: str,
        retryable: bool,
        backoff_seconds: float,
        now_iso: str,
    ) -> Job:
        """Reschedule failed job or send to DEAD_LETTER."""
        can_retry = retryable and job.attempt_count < job.max_attempts
        status = JobStatus.PENDING if can_retry else JobStatus.DEAD_LETTER
        next_avail = add_iso_seconds(now_iso, backoff_seconds) if can_retry else now_iso
        updated = replace(
            job,
            job_status=status,
            available_at=next_avail,
            locked_until=None,
            locked_by=None,
            last_error_code=error_code,
            last_error_message=error_message,
            updated_at=now_iso,
        )
        with self._pool.connection() as conn, conn.transaction(), conn.cursor() as cur:
            cur.execute(
                "UPDATE job SET job_status = %s, available_at = %s, locked_until = NULL, "
                "locked_by = NULL, last_error_code = %s, last_error_message = %s, updated_at = %s "
                "WHERE job_id = %s",
                (status.value, next_avail, error_code, error_message, now_iso, job.job_id),
            )
        return updated

    def claim_pending_events(
        self, limit: int, lease_seconds: int, now_iso: str
    ) -> tuple[OutboxEvent, ...]:
        """Claim pending outbox events via FOR UPDATE SKIP LOCKED."""
        lease_iso = add_iso_seconds(now_iso, lease_seconds)
        with self._pool.connection() as conn, conn.transaction(), conn.cursor() as cur:
            rows = cur.execute(
                "SELECT * FROM outbox_event WHERE event_status = 'PENDING' AND available_at <= %s "
                "AND (locked_until IS NULL OR locked_until <= %s) ORDER BY available_at ASC "
                "FOR UPDATE SKIP LOCKED LIMIT %s",
                (now_iso, now_iso, limit),
            ).fetchall()
            claimed: list[OutboxEvent] = []
            for r in rows:
                ev = map_outbox_event(r)
                upd = replace(ev, attempt_count=ev.attempt_count + 1, locked_until=lease_iso)
                cur.execute(
                    "UPDATE outbox_event SET attempt_count = %s, locked_until = %s "
                    "WHERE outbox_event_id = %s",
                    (upd.attempt_count, upd.locked_until, upd.outbox_event_id),
                )
                claimed.append(upd)
            return tuple(claimed)

    def mark_dispatched(self, outbox_event_id: str, now_iso: str) -> None:
        """Mark outbox event DISPATCHED."""
        with self._pool.connection() as conn, conn.transaction(), conn.cursor() as cur:
            cur.execute(
                "UPDATE outbox_event SET event_status = %s, locked_until = NULL, "
                "dispatched_at = %s WHERE outbox_event_id = %s",
                (OutboxStatus.DISPATCHED.value, now_iso, outbox_event_id),
            )

    def record_dispatch_failure(
        self,
        event: OutboxEvent,
        *,
        error_message: str,
        backoff_seconds: float,
        now_iso: str,
    ) -> OutboxEvent:
        """Schedule outbox retry or mark FAILED."""
        can_retry = event.attempt_count < event.max_attempts
        status = OutboxStatus.PENDING if can_retry else OutboxStatus.FAILED
        next_avail = add_iso_seconds(now_iso, backoff_seconds) if can_retry else now_iso
        updated = replace(
            event,
            event_status=status,
            available_at=next_avail,
            locked_until=None,
            last_error=error_message,
        )
        with self._pool.connection() as conn, conn.transaction(), conn.cursor() as cur:
            cur.execute(
                "UPDATE outbox_event SET event_status = %s, available_at = %s, "
                "locked_until = NULL, last_error = %s WHERE outbox_event_id = %s",
                (status.value, next_avail, error_message, event.outbox_event_id),
            )
        return updated

    def list_events_for_case(self, expense_case_id: str) -> Sequence[OutboxEvent]:
        """List outbox events for an ExpenseCase."""
        with self._pool.connection() as conn, conn.cursor() as cur:
            rows = cur.execute(
                "SELECT * FROM outbox_event WHERE expense_case_id = %s ORDER BY created_at ASC",
                (expense_case_id,),
            ).fetchall()
            return [map_outbox_event(r) for r in rows]
