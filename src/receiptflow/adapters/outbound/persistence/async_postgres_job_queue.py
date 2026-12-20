"""Asynchronous PostgreSQL 16 SKIP LOCKED job queue with fencing epochs plus LISTEN."""

import asyncio
from dataclasses import replace
from datetime import timedelta
from typing import Any

from psycopg import AsyncConnection
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import AsyncConnectionPool

from receiptflow.adapters.outbound.persistence.postgres_v2_mappers import (
    map_pg_case,
    map_pg_job,
    map_pg_version,
    parse_iso_dt,
    to_iso_utc,
)
from receiptflow.domain.entities import Job
from receiptflow.domain.enums import CaseProcessingStatus, JobStatus
from receiptflow.ports.async_repositories import ClaimedJobBundle


class AsyncPostgresJobQueueMixin:
    """Implements AsyncJobQueuePort over PostgreSQL 16 AsyncConnectionPool."""

    _dsn: str
    _pool: AsyncConnectionPool[Any]

    async def claim_next_job_bundle(
        self, worker_id: str, lease_seconds: int, now_iso: str
    ) -> ClaimedJobBundle | None:
        """Atomically claim one job via Partial Index SKIP LOCKED joining version plus case."""
        now_dt = parse_iso_dt(now_iso)
        lease_dt = now_dt + timedelta(seconds=lease_seconds)
        async with self._pool.connection() as conn, conn.transaction(), conn.cursor() as cur:
            job_row = await (
                await cur.execute(
                    """
                    WITH next_job AS (
                        SELECT job_id
                        FROM job
                        WHERE job_status IN ('PENDING', 'RUNNING')
                          AND next_poll_at <= %s
                        ORDER BY next_poll_at ASC
                        FOR UPDATE SKIP LOCKED
                        LIMIT 1
                    )
                    UPDATE job AS j
                    SET job_status = 'RUNNING',
                        attempt_count = j.attempt_count + 1,
                        lease_epoch = j.lease_epoch + 1,
                        locked_by = %s,
                        locked_until = %s,
                        next_poll_at = %s,
                        updated_at = %s
                    FROM next_job
                    WHERE j.job_id = next_job.job_id
                    RETURNING j.*
                    """,
                    (now_dt, worker_id, lease_dt, lease_dt, now_dt),
                )
            ).fetchone()
            if job_row is None:
                return None

            job_entity = map_pg_job(job_row)
            await cur.execute(
                """
                UPDATE expense_case
                SET processing_status = %s, updated_at = %s
                WHERE expense_case_id = %s
                  AND processing_status IN ('SUBMITTED', 'EXTRACTING')
                """,
                (CaseProcessingStatus.EXTRACTING.value, now_dt, job_entity.expense_case_id),
            )
            case_row = await (
                await cur.execute(
                    "SELECT * FROM expense_case WHERE expense_case_id = %s",
                    (job_entity.expense_case_id,),
                )
            ).fetchone()
            ver_row = await (
                await cur.execute(
                    "SELECT * FROM submission_version WHERE submission_version_id = %s",
                    (job_entity.submission_version_id,),
                )
            ).fetchone()
            if case_row is None or ver_row is None:
                return None
            return ClaimedJobBundle(
                job=job_entity,
                version=map_pg_version(ver_row),
                case=map_pg_case(case_row),
            )

    async def renew_job_lease(
        self, job_id: str, worker_id: str, lease_epoch: int, lease_seconds: int
    ) -> bool:
        """Extend active job lease verifying worker ownership plus fencing epoch."""
        async with self._pool.connection() as conn, conn.transaction(), conn.cursor() as cur:
            res = await cur.execute(
                """
                UPDATE job
                SET locked_until = NOW() + (%s * INTERVAL '1 second'),
                    next_poll_at = NOW() + (%s * INTERVAL '1 second'),
                    updated_at = NOW()
                WHERE job_id = %s
                  AND job_status = 'RUNNING'
                  AND locked_by = %s
                  AND lease_epoch = %s
                """,
                (lease_seconds, lease_seconds, job_id, worker_id, lease_epoch),
            )
            return bool(res.rowcount and res.rowcount > 0)

    async def save_job_checkpoint(
        self,
        job_id: str,
        worker_id: str,
        lease_epoch: int,
        checkpoint: dict[str, Any],
        lease_seconds: int,
    ) -> bool:
        """Persist intermediate OCR step checkpoint while extending lease atomically."""
        async with self._pool.connection() as conn, conn.transaction(), conn.cursor() as cur:
            res = await cur.execute(
                """
                UPDATE job
                SET checkpoint_json = %s,
                    locked_until = NOW() + (%s * INTERVAL '1 second'),
                    next_poll_at = NOW() + (%s * INTERVAL '1 second'),
                    updated_at = NOW()
                WHERE job_id = %s
                  AND job_status = 'RUNNING'
                  AND locked_by = %s
                  AND lease_epoch = %s
                """,
                (Jsonb(checkpoint), lease_seconds, lease_seconds, job_id, worker_id, lease_epoch),
            )
            return bool(res.rowcount and res.rowcount > 0)

    async def reschedule_or_dead_letter(
        self,
        job: Job,
        *,
        error_code: str,
        error_message: str,
        retryable: bool,
        backoff_seconds: float,
        now_iso: str,
    ) -> Job:
        """Reschedule failed job or move to DEAD_LETTER verifying lease_epoch."""
        now_dt = parse_iso_dt(now_iso)
        can_retry = retryable and job.attempt_count < job.max_attempts
        status = JobStatus.PENDING if can_retry else JobStatus.DEAD_LETTER
        next_dt = now_dt + timedelta(seconds=backoff_seconds) if can_retry else now_dt
        next_iso = to_iso_utc(next_dt)

        async with self._pool.connection() as conn, conn.transaction(), conn.cursor() as cur:
            await cur.execute(
                """
                UPDATE job
                SET job_status = %s,
                    available_at = %s,
                    next_poll_at = %s,
                    locked_until = NULL,
                    locked_by = NULL,
                    last_error_code = %s,
                    last_error_message = %s,
                    updated_at = %s
                WHERE job_id = %s AND lease_epoch = %s
                """,
                (
                    status.value,
                    next_dt,
                    next_dt,
                    error_code,
                    error_message,
                    now_dt,
                    job.job_id,
                    job.lease_epoch,
                ),
            )
        return replace(
            job,
            job_status=status,
            available_at=next_iso,
            locked_until=None,
            locked_by=None,
            last_error_code=error_code,
            last_error_message=error_message,
            updated_at=now_iso,
        )

    async def list_recent_jobs(self, *, limit: int = 50) -> tuple[Job, ...]:
        """Return most recent extraction jobs ordered newest first."""
        async with self._pool.connection() as conn, conn.cursor() as cur:
            rows = await (
                await cur.execute(
                    "SELECT * FROM job ORDER BY created_at DESC LIMIT %s",
                    (limit,),
                )
            ).fetchall()
            return tuple(map_pg_job(r) for r in rows)

    async def wait_for_job_signal(self, timeout_seconds: float) -> None:
        """Await PostgreSQL LISTEN notification on receiptflow_jobs channel."""
        await self._listen_channel_once("receiptflow_jobs", timeout_seconds)

    async def _listen_channel_once(self, channel: str, timeout_seconds: float) -> None:
        listen_dsn = getattr(self, "_direct_dsn", self._dsn)
        try:
            async with await AsyncConnection.connect(
                listen_dsn, autocommit=True, row_factory=dict_row
            ) as lconn:
                await lconn.execute(f"LISTEN {channel}")
                gen = lconn.notifies(timeout=timeout_seconds, stop_after=1)
                async for _ in gen:
                    break
        except Exception:
            await asyncio.sleep(min(1.0, max(0.05, timeout_seconds)))
