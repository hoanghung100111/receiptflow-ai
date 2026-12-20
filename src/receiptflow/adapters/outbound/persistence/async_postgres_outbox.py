"""Asynchronous PostgreSQL 16 transactional outbox operations with LISTEN wakeup."""

from collections.abc import Sequence
from dataclasses import replace
from datetime import timedelta
from typing import Any

from psycopg_pool import AsyncConnectionPool

from receiptflow.adapters.outbound.persistence.postgres_v2_mappers import (
    map_pg_outbox,
    parse_iso_dt,
    to_iso_utc,
)
from receiptflow.domain.entities import ExpenseCase, OutboxEvent, SyncRecord
from receiptflow.domain.enums import OutboxStatus


class AsyncPostgresOutboxMixin:
    """Implements AsyncOutboxRepositoryPort over PostgreSQL 16 AsyncConnectionPool."""

    _pool: AsyncConnectionPool[Any]

    async def _listen_channel_once(self, channel: str, timeout_seconds: float) -> None:
        raise NotImplementedError

    async def claim_pending_events(
        self, worker_id: str, limit: int, lease_seconds: int, now_iso: str
    ) -> tuple[OutboxEvent, ...]:
        """Claim pending outbox events via Partial Index SKIP LOCKED incrementing lease_epoch."""
        now_dt = parse_iso_dt(now_iso)
        lease_dt = now_dt + timedelta(seconds=lease_seconds)
        async with self._pool.connection() as conn, conn.transaction(), conn.cursor() as cur:
            rows = await (
                await cur.execute(
                    """
                    WITH due_events AS (
                        SELECT outbox_event_id
                        FROM outbox_event
                        WHERE event_status IN ('PENDING', 'RUNNING')
                          AND next_poll_at <= %s
                        ORDER BY next_poll_at ASC
                        FOR UPDATE SKIP LOCKED
                        LIMIT %s
                    )
                    UPDATE outbox_event AS o
                    SET event_status = 'RUNNING',
                        attempt_count = o.attempt_count + 1,
                        lease_epoch = o.lease_epoch + 1,
                        locked_by = %s,
                        locked_until = %s,
                        next_poll_at = %s
                    FROM due_events
                    WHERE o.outbox_event_id = due_events.outbox_event_id
                    RETURNING o.*
                    """,
                    (now_dt, limit, worker_id, lease_dt, lease_dt),
                )
            ).fetchall()
            return tuple(map_pg_outbox(r) for r in rows)

    async def mark_dispatched(
        self,
        outbox_event_id: str,
        now_iso: str,
        *,
        updated_case: ExpenseCase | None = None,
        sync_record: SyncRecord | None = None,
    ) -> None:
        """Mark outbox event DISPATCHED optionally recording direct sink outcome atomically."""
        now_dt = parse_iso_dt(now_iso)
        async with self._pool.connection() as conn, conn.transaction(), conn.cursor() as cur:
            await cur.execute(
                """
                UPDATE outbox_event
                SET event_status = %s, locked_until = NULL, locked_by = NULL, dispatched_at = %s
                WHERE outbox_event_id = %s
                """,
                (OutboxStatus.DISPATCHED.value, now_dt, outbox_event_id),
            )
            if updated_case is not None and sync_record is not None:
                await cur.execute(
                    "UPDATE expense_case SET sync_status = %s, updated_at = %s "
                    "WHERE expense_case_id = %s",
                    (updated_case.sync_status.value, now_dt, updated_case.expense_case_id),
                )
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

    async def record_dispatch_failure(
        self,
        event: OutboxEvent,
        *,
        error_message: str,
        backoff_seconds: float,
        now_iso: str,
    ) -> OutboxEvent:
        """Schedule outbox retry or mark FAILED when max_attempts is reached."""
        now_dt = parse_iso_dt(now_iso)
        can_retry = event.attempt_count < event.max_attempts
        status = OutboxStatus.PENDING if can_retry else OutboxStatus.FAILED
        next_dt = now_dt + timedelta(seconds=backoff_seconds) if can_retry else now_dt

        async with self._pool.connection() as conn, conn.transaction(), conn.cursor() as cur:
            await cur.execute(
                """
                UPDATE outbox_event
                SET event_status = %s, available_at = %s, next_poll_at = %s,
                    locked_until = NULL, locked_by = NULL, last_error = %s
                WHERE outbox_event_id = %s
                """,
                (status.value, next_dt, next_dt, error_message, event.outbox_event_id),
            )
        return replace(
            event,
            event_status=status,
            available_at=to_iso_utc(next_dt),
            locked_until=None,
            locked_by=None,
            last_error=error_message,
        )

    async def list_events_for_case(self, expense_case_id: str) -> Sequence[OutboxEvent]:
        """List outbox events for an ExpenseCase."""
        async with self._pool.connection() as conn, conn.cursor() as cur:
            rows = await (
                await cur.execute(
                    "SELECT * FROM outbox_event WHERE expense_case_id = %s ORDER BY created_at ASC",
                    (expense_case_id,),
                )
            ).fetchall()
            return [map_pg_outbox(r) for r in rows]

    async def list_recent_outbox_events(self, *, limit: int = 50) -> tuple[OutboxEvent, ...]:
        """Return most recent outbox events ordered newest first."""
        async with self._pool.connection() as conn, conn.cursor() as cur:
            rows = await (
                await cur.execute(
                    "SELECT * FROM outbox_event ORDER BY created_at DESC LIMIT %s",
                    (limit,),
                )
            ).fetchall()
            return tuple(map_pg_outbox(r) for r in rows)

    async def requeue_outbox_event(self, outbox_event_id: str) -> bool:
        """Reset an outbox event back to PENDING and emit PostgreSQL NOTIFY."""
        async with self._pool.connection() as conn, conn.cursor() as cur:
            row = await (
                await cur.execute(
                    "UPDATE outbox_event SET event_status = 'PENDING', attempt_count = 0, "
                    "locked_until = NULL, available_at = NOW(), last_error = NULL "
                    "WHERE outbox_event_id = %s RETURNING outbox_event_id::text",
                    (outbox_event_id,),
                )
            ).fetchone()
            if row is None:
                return False
            await cur.execute("SELECT pg_notify('receiptflow_outbox', %s)", (outbox_event_id,))
            return True

    async def wait_for_outbox_signal(self, timeout_seconds: float) -> None:
        """Await PostgreSQL LISTEN notification on receiptflow_outbox channel."""
        await self._listen_channel_once("receiptflow_outbox", timeout_seconds)
