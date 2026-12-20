"""Asynchronous PostgreSQL 16 aggregate repository with cursor pagination plus migrations."""

import base64
from pathlib import Path
from typing import Any

from psycopg import AsyncConnection
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from receiptflow.adapters.outbound.persistence.async_postgres_dedup import (
    AsyncPostgresDedupMixin,
)
from receiptflow.adapters.outbound.persistence.async_postgres_job_queue import (
    AsyncPostgresJobQueueMixin,
)
from receiptflow.adapters.outbound.persistence.async_postgres_outbox import (
    AsyncPostgresOutboxMixin,
)
from receiptflow.adapters.outbound.persistence.async_postgres_writes import (
    AsyncPostgresWriteMixin,
)
from receiptflow.adapters.outbound.persistence.postgres_v2_mappers import (
    map_pg_audit,
    map_pg_case,
    map_pg_decision,
    map_pg_extraction_run,
    map_pg_report,
    map_pg_sync_record,
    map_pg_version,
    parse_iso_dt,
)
from receiptflow.adapters.outbound.persistence.sql_migrator import apply_postgres_migrations
from receiptflow.domain.entities import (
    AuditEvent,
    ExpenseReport,
    ExtractionRun,
    ReviewDecision,
)
from receiptflow.ports.async_repositories import CaseListPage
from receiptflow.ports.repositories import CaseAggregateSnapshot


def encode_case_cursor(created_at_iso: str, case_id: str) -> str:
    """Encode keyset pagination cursor from created_at timestamp plus case UUID."""
    raw = f"{created_at_iso}|{case_id}".encode()
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def decode_case_cursor(cursor: str) -> tuple[str, str] | None:
    """Decode keyset pagination cursor returning (created_at_iso, case_id)."""
    try:
        padded = cursor + ("=" * (-len(cursor) % 4))
        decoded = base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8")
        ts_part, id_part = decoded.split("|", maxsplit=1)
        return ts_part, id_part
    except Exception:
        return None


class AsyncPostgresPersistenceAdapter(
    AsyncPostgresJobQueueMixin,
    AsyncPostgresOutboxMixin,
    AsyncPostgresDedupMixin,
    AsyncPostgresWriteMixin,
):
    """Non-blocking PostgreSQL 16 repository implementing AsyncCaseRepositoryPort."""

    def __init__(
        self,
        dsn: str,
        migrations_dir: Path,
        *,
        read_dsn: str | None = None,
        direct_dsn: str | None = None,
        min_size: int = 1,
        max_size: int = 10,
        timeout_seconds: float = 5.0,
    ) -> None:
        self._dsn = dsn
        self._direct_dsn = direct_dsn or dsn
        self._migrations_dir = migrations_dir
        conn_kwargs: dict[str, Any] = {"row_factory": dict_row}
        if direct_dsn and direct_dsn != dsn:
            conn_kwargs["prepare_threshold"] = None
        self._pool: AsyncConnectionPool[Any] = AsyncConnectionPool(
            conninfo=dsn,
            min_size=min_size,
            max_size=max_size,
            timeout=timeout_seconds,
            kwargs=conn_kwargs,
            open=False,
        )
        self._has_separate_read_pool = bool(read_dsn and read_dsn != dsn)
        self._read_pool: AsyncConnectionPool[Any] = (
            AsyncConnectionPool(
                conninfo=read_dsn,
                min_size=min_size,
                max_size=max_size,
                timeout=timeout_seconds,
                kwargs=conn_kwargs,
                open=False,
            )
            if self._has_separate_read_pool and read_dsn is not None
            else self._pool
        )

    async def initialize(self) -> None:
        """Open primary/read pools running advisory-locked migrations via direct session DSN."""
        await self._pool.open(wait=True)
        if self._has_separate_read_pool:
            await self._read_pool.open(wait=True)
        async with await AsyncConnection.connect(
            self._direct_dsn, row_factory=dict_row
        ) as mig_conn:
            await apply_postgres_migrations(mig_conn, self._migrations_dir)

    async def close(self) -> None:
        """Close underlying async connection pools gracefully."""
        if self._has_separate_read_pool:
            await self._read_pool.close()
        await self._pool.close()

    async def ping_ready(self) -> bool:
        """Verify live PostgreSQL reachability."""
        try:
            async with self._pool.connection() as conn, conn.cursor() as cur:
                await cur.execute("SELECT 1")
            return True
        except Exception:
            return False

    async def get_case_snapshot(self, expense_case_id: str) -> CaseAggregateSnapshot | None:
        """Load complete ExpenseCase aggregate using psycopg pipelining to minimize round-trips."""
        async with self._pool.connection() as conn, conn.pipeline():
            c_case = await conn.execute(
                "SELECT * FROM expense_case WHERE expense_case_id = %s",
                (expense_case_id,),
            )
            c_vers = await conn.execute(
                "SELECT * FROM submission_version WHERE expense_case_id = %s "
                "ORDER BY version_number ASC",
                (expense_case_id,),
            )
            c_sync = await conn.execute(
                "SELECT * FROM sync_record WHERE expense_case_id = %s ORDER BY synced_at ASC",
                (expense_case_id,),
            )
            case_row = await c_case.fetchone()
            if case_row is None:
                return None
            versions = tuple(map_pg_version(r) for r in await c_vers.fetchall())
            sync_rows = await c_sync.fetchall()

            runs: dict[str, ExtractionRun] = {}
            decisions: dict[str, ReviewDecision] = {}
            ver_ids = [v.submission_version_id for v in versions]
            if ver_ids:
                c_runs = await conn.execute(
                    "SELECT * FROM extraction_run WHERE submission_version_id = ANY(%s)",
                    (ver_ids,),
                )
                c_decs = await conn.execute(
                    "SELECT * FROM review_decision WHERE submission_version_id = ANY(%s)",
                    (ver_ids,),
                )
                for r in await c_runs.fetchall():
                    mr = map_pg_extraction_run(r)
                    runs[mr.submission_version_id] = mr
                for d in await c_decs.fetchall():
                    md = map_pg_decision(d)
                    decisions[md.submission_version_id] = md

            return CaseAggregateSnapshot(
                case=map_pg_case(case_row),
                versions=versions,
                extraction_runs=runs,
                review_decisions=decisions,
                sync_records=tuple(map_pg_sync_record(s) for s in sync_rows),
            )

    async def get_case_by_idempotency_key(
        self, submitter_user_id: str, idempotency_key: str
    ) -> CaseAggregateSnapshot | None:
        """Lookup existing ExpenseCase created under caller Idempotency-Key."""
        async with self._pool.connection() as conn, conn.cursor() as cur:
            row = await (
                await cur.execute(
                    "SELECT expense_case_id FROM expense_case "
                    "WHERE submitter_user_id = %s AND idempotency_key = %s LIMIT 1",
                    (submitter_user_id, idempotency_key),
                )
            ).fetchone()
            if row is None:
                return None
        return await self.get_case_snapshot(str(row["expense_case_id"]))

    async def list_cases_page(
        self,
        *,
        submitter_user_id: str | None = None,
        processing_status: str | None = None,
        expense_report_id: str | None = None,
        cursor: str | None = None,
        limit: int = 50,
    ) -> CaseListPage:
        """List ExpenseCase summaries using O(log N) keyset cursor pagination."""
        clauses: list[str] = []
        params: list[Any] = []
        if submitter_user_id is not None:
            clauses.append("submitter_user_id = %s")
            params.append(submitter_user_id)
        if processing_status is not None:
            clauses.append("processing_status = %s")
            params.append(processing_status)
        if expense_report_id is not None:
            clauses.append("expense_report_id = %s")
            params.append(expense_report_id)
        if cursor:
            parsed_cur = decode_case_cursor(cursor)
            if parsed_cur is not None:
                cur_ts, cur_id = parsed_cur
                clauses.append("(created_at, expense_case_id) < (%s, %s)")
                params.extend((parse_iso_dt(cur_ts), cur_id))

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        fetch_limit = max(1, min(200, limit)) + 1
        params.append(fetch_limit)

        async with self._pool.connection() as conn, conn.cursor() as cur:
            rows = await (
                await cur.execute(
                    f"SELECT * FROM expense_case {where_sql} "
                    "ORDER BY created_at DESC, expense_case_id DESC LIMIT %s",
                    params,
                )
            ).fetchall()

        mapped = [map_pg_case(r) for r in rows]
        has_more = len(mapped) > limit
        page_items = tuple(mapped[:limit])
        next_cur = (
            encode_case_cursor(page_items[-1].created_at, page_items[-1].expense_case_id)
            if (has_more and page_items)
            else None
        )
        return CaseListPage(items=page_items, next_cursor=next_cur)

    async def list_expense_reports(
        self, *, submitter_user_id: str | None = None, limit: int = 50
    ) -> tuple[ExpenseReport, ...]:
        """List ExpenseReport envelopes visible to actor."""
        async with self._pool.connection() as conn, conn.cursor() as cur:
            if submitter_user_id:
                rows = await (
                    await cur.execute(
                        "SELECT * FROM expense_report WHERE submitter_user_id = %s "
                        "ORDER BY created_at DESC LIMIT %s",
                        (submitter_user_id, limit),
                    )
                ).fetchall()
            else:
                rows = await (
                    await cur.execute(
                        "SELECT * FROM expense_report ORDER BY created_at DESC LIMIT %s",
                        (limit,),
                    )
                ).fetchall()
            return tuple(map_pg_report(r) for r in rows)

    async def list_audit_events(self, expense_case_id: str) -> tuple[AuditEvent, ...]:
        """Return chronological audit trail entries for an ExpenseCase."""
        async with self._pool.connection() as conn, conn.cursor() as cur:
            rows = await (
                await cur.execute(
                    "SELECT * FROM audit_event WHERE expense_case_id = %s ORDER BY occurred_at ASC",
                    (expense_case_id,),
                )
            ).fetchall()
            return tuple(map_pg_audit(r) for r in rows)
