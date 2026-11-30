"""SQLite background job queue plus transactional outbox operations."""

import sqlite3
import threading
from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import replace
from datetime import datetime, timedelta

from receiptflow.adapters.outbound.persistence.row_mappers import (
    map_expense_case,
    map_job,
    map_outbox_event,
)
from receiptflow.domain.entities import ExpenseCase, Job, OutboxEvent
from receiptflow.domain.enums import JobStatus, OutboxStatus


def add_iso_seconds(iso_str: str, seconds: float) -> str:
    """Return UTC ISO-8601 timestamp shifted forward by seconds."""
    dt = datetime.fromisoformat(iso_str.replace("Z", "+00:00"))
    return (dt + timedelta(seconds=seconds)).strftime("%Y-%m-%dT%H:%M:%SZ")


class SqliteQueueOutboxMixin(ABC):
    """Implements JobQueuePort plus OutboxRepositoryPort over SQLite connections."""

    _lock: threading.Lock

    @abstractmethod
    def _connect(self) -> sqlite3.Connection:
        """Open a configured SQLite connection."""

    def claim_next_job(self, worker_id: str, lease_seconds: int, now_iso: str) -> Job | None:
        """Claim earliest pending or lease-expired running extraction job."""
        lease_iso = add_iso_seconds(now_iso, lease_seconds)
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM job WHERE (job_status = 'PENDING' AND available_at <= ?) "
                "OR (job_status = 'RUNNING' AND locked_until IS NOT NULL AND locked_until <= ?) "
                "ORDER BY available_at ASC LIMIT 1",
                (now_iso, now_iso),
            ).fetchone()
            if row is None:
                return None
            existing = map_job(dict(row))
            claimed = replace(
                existing,
                job_status=JobStatus.RUNNING,
                attempt_count=existing.attempt_count + 1,
                locked_until=lease_iso,
                locked_by=worker_id,
                updated_at=now_iso,
            )
            conn.execute(
                "UPDATE job SET job_status = ?, attempt_count = ?, locked_until = ?, "
                "locked_by = ?, updated_at = ? WHERE job_id = ?",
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
        """Transition claimed ExpenseCase into EXTRACTING status."""
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM expense_case WHERE expense_case_id = ?", (expense_case_id,)
            ).fetchone()
            assert row is not None
            updated = map_expense_case(dict(row)).mark_extracting(now_iso)
            conn.execute(
                "UPDATE expense_case SET processing_status = ?, updated_at = ? "
                "WHERE expense_case_id = ?",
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
        """Schedule job retry or transition into DEAD_LETTER."""
        can_retry = retryable and job.attempt_count < job.max_attempts
        next_status = JobStatus.PENDING if can_retry else JobStatus.DEAD_LETTER
        next_avail = add_iso_seconds(now_iso, backoff_seconds) if can_retry else now_iso
        updated = replace(
            job,
            job_status=next_status,
            available_at=next_avail,
            locked_until=None,
            locked_by=None,
            last_error_code=error_code,
            last_error_message=error_message,
            updated_at=now_iso,
        )
        with self._lock, self._connect() as conn:
            conn.execute(
                "UPDATE job SET job_status = ?, available_at = ?, locked_until = NULL, "
                "locked_by = NULL, last_error_code = ?, last_error_message = ?, updated_at = ? "
                "WHERE job_id = ?",
                (
                    updated.job_status.value,
                    updated.available_at,
                    updated.last_error_code,
                    updated.last_error_message,
                    updated.updated_at,
                    updated.job_id,
                ),
            )
        return updated

    def claim_pending_events(
        self, limit: int, lease_seconds: int, now_iso: str
    ) -> tuple[OutboxEvent, ...]:
        """Claim pending outbox events with lease protection."""
        lease_iso = add_iso_seconds(now_iso, lease_seconds)
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM outbox_event WHERE event_status = 'PENDING' AND available_at <= ? "
                "AND (locked_until IS NULL OR locked_until <= ?) ORDER BY available_at ASC LIMIT ?",
                (now_iso, now_iso, limit),
            ).fetchall()
            claimed: list[OutboxEvent] = []
            for r in rows:
                ev = map_outbox_event(dict(r))
                upd = replace(ev, attempt_count=ev.attempt_count + 1, locked_until=lease_iso)
                conn.execute(
                    "UPDATE outbox_event SET attempt_count = ?, locked_until = ? "
                    "WHERE outbox_event_id = ?",
                    (upd.attempt_count, upd.locked_until, upd.outbox_event_id),
                )
                claimed.append(upd)
            return tuple(claimed)

    def mark_dispatched(self, outbox_event_id: str, now_iso: str) -> None:
        """Mark outbox event DISPATCHED."""
        with self._lock, self._connect() as conn:
            conn.execute(
                "UPDATE outbox_event SET event_status = ?, locked_until = NULL, dispatched_at = ? "
                "WHERE outbox_event_id = ?",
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
        """Retry outbox event or mark FAILED."""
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
        with self._lock, self._connect() as conn:
            conn.execute(
                "UPDATE outbox_event SET event_status = ?, available_at = ?, locked_until = NULL, "
                "last_error = ? WHERE outbox_event_id = ?",
                (status.value, next_avail, error_message, event.outbox_event_id),
            )
        return updated

    def list_events_for_case(self, expense_case_id: str) -> Sequence[OutboxEvent]:
        """List outbox events belonging to an ExpenseCase."""
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM outbox_event WHERE expense_case_id = ? ORDER BY created_at ASC",
                (expense_case_id,),
            ).fetchall()
            return [map_outbox_event(dict(r)) for r in rows]
