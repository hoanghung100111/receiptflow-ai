"""Role-gated FastAPI router powering Auth Me, Finance Analytics, System Admin Console."""

import asyncio
import json
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import asdict
from typing import Annotated, Any

from fastapi import APIRouter, Header, Query, Request
from fastapi.responses import StreamingResponse

from receiptflow.adapters.inbound.http.sse_broadcaster import (
    SharedSpendSummaryCache,
    SseTicketStore,
)
from receiptflow.adapters.outbound.observability.otel_prometheus_telemetry import (
    OtelPrometheusTelemetryAdapter,
)
from receiptflow.adapters.outbound.observability.soc_security_logger import (
    DEFAULT_SOC_LOGGER,
)
from receiptflow.domain.enums import UserRole
from receiptflow.domain.exceptions import AuthorizationError, ResourceNotFoundError
from receiptflow.domain.incident_diagnostician import IncidentDiagnostician, SloPolicy
from receiptflow.ports.async_repositories import (
    AsyncCaseRepositoryPort,
    AsyncJobQueuePort,
    AsyncOutboxRepositoryPort,
)
from receiptflow.ports.security import AuthenticatorPort

DrainFn = Callable[[str], Awaitable[tuple[bool, int]]]


def _allowed_portals(role: UserRole) -> list[str]:
    if role == UserRole.ADMIN:
        return ["employee", "finance", "admin"]
    if role == UserRole.REVIEWER:
        return ["employee", "finance"]
    return ["employee"]


def build_admin_router(
    *,
    authenticator: AuthenticatorPort,
    repo: AsyncCaseRepositoryPort,
    job_queue: AsyncJobQueuePort,
    outbox_repo: AsyncOutboxRepositoryPort,
    telemetry_adapter: OtelPrometheusTelemetryAdapter,
    slo_policy: SloPolicy,
    platform_meta: dict[str, Any],
    drain_workers: DrainFn | None = None,
) -> APIRouter:
    """Create role-gated router serving /v1/auth/me, /v1/analytics/*, /v1/admin/*."""
    router = APIRouter(prefix="/v1", tags=["portal-admin"])
    diagnostician = IncidentDiagnostician(slo_policy)
    sse_tickets = SseTicketStore()
    summary_cache = SharedSpendSummaryCache(ttl_seconds=2.5)

    @router.get("/auth/me")
    async def get_current_actor(
        authorization: Annotated[str | None, Header()] = None,
    ) -> dict[str, Any]:
        actor = authenticator.authenticate_bearer(authorization)
        return {
            "user_id": actor.user_id,
            "role": actor.role.value,
            "approval_limit_vnd": str(actor.approval_limit_vnd),
            "can_force_reclaim": actor.can_force_reclaim,
            "allowed_portals": _allowed_portals(actor.role),
        }

    @router.get("/analytics/spend-summary")
    async def get_spend_summary(
        authorization: Annotated[str | None, Header()] = None,
    ) -> dict[str, Any]:
        actor = authenticator.authenticate_bearer(authorization)
        if actor.role not in (UserRole.REVIEWER, UserRole.ADMIN):
            raise AuthorizationError("Finance analytics requires REVIEWER or ADMIN role")
        return await repo.get_spend_summary()

    @router.get("/admin/overview")
    async def get_admin_overview(
        authorization: Annotated[str | None, Header()] = None,
    ) -> dict[str, Any]:
        actor = authenticator.authenticate_bearer(authorization)
        if actor.role != UserRole.ADMIN:
            raise AuthorizationError("System Admin Console requires ADMIN role")

        jobs = await job_queue.list_recent_jobs(limit=100)
        events = await outbox_repo.list_recent_outbox_events(limit=100)
        job_counts: dict[str, int] = {}
        for j in jobs:
            job_counts[j.job_status.value] = job_counts.get(j.job_status.value, 0) + 1
        outbox_counts: dict[str, int] = {}
        for e in events:
            outbox_counts[e.event_status.value] = outbox_counts.get(e.event_status.value, 0) + 1

        snap = telemetry_adapter.aggregator.snapshot(
            latency_threshold_ms=slo_policy.latency_threshold_ms
        )
        diagnosis = diagnostician.diagnose(snap)
        return {
            "platform": platform_meta,
            "queues": {"jobs": job_counts, "outbox": outbox_counts},
            "sre": asdict(diagnosis),
        }

    @router.get("/admin/jobs")
    async def list_admin_jobs(
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
        authorization: Annotated[str | None, Header()] = None,
    ) -> dict[str, Any]:
        actor = authenticator.authenticate_bearer(authorization)
        if actor.role != UserRole.ADMIN:
            raise AuthorizationError("System Admin Console requires ADMIN role")
        jobs = await job_queue.list_recent_jobs(limit=limit)
        return {
            "items": [
                {
                    "job_id": j.job_id,
                    "expense_case_id": j.expense_case_id,
                    "submission_version_id": j.submission_version_id,
                    "job_status": j.job_status.value,
                    "attempt_count": j.attempt_count,
                    "max_attempts": j.max_attempts,
                    "lease_epoch": j.lease_epoch,
                    "locked_by": j.locked_by,
                    "last_error_code": j.last_error_code,
                    "last_error_message": j.last_error_message,
                    "created_at": j.created_at,
                    "updated_at": j.updated_at,
                }
                for j in jobs
            ]
        }

    @router.get("/admin/outbox")
    async def list_admin_outbox(
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
        authorization: Annotated[str | None, Header()] = None,
    ) -> dict[str, Any]:
        actor = authenticator.authenticate_bearer(authorization)
        if actor.role != UserRole.ADMIN:
            raise AuthorizationError("System Admin Console requires ADMIN role")
        events = await outbox_repo.list_recent_outbox_events(limit=limit)
        return {
            "items": [
                {
                    "outbox_event_id": e.outbox_event_id,
                    "event_type": e.event_type.value,
                    "expense_case_id": e.expense_case_id,
                    "event_status": e.event_status.value,
                    "attempt_count": e.attempt_count,
                    "max_attempts": e.max_attempts,
                    "idempotency_key": e.idempotency_key,
                    "last_error": e.last_error,
                    "created_at": e.created_at,
                    "dispatched_at": e.dispatched_at,
                }
                for e in events
            ]
        }

    @router.post("/admin/workers/drain")
    async def trigger_worker_drain(
        authorization: Annotated[str | None, Header()] = None,
    ) -> dict[str, Any]:
        actor = authenticator.authenticate_bearer(authorization)
        if actor.role != UserRole.ADMIN:
            raise AuthorizationError("Only ADMIN actors may trigger manual worker drain")
        if drain_workers is None:
            return {"extracted": False, "outbox_dispatched": 0}
        extracted, outbox_sent = await drain_workers(f"admin-{actor.user_id[:8]}")
        return {"extracted": extracted, "outbox_dispatched": outbox_sent}

    @router.get("/cases/{expense_case_id}/audit")
    async def list_case_audit_trail(
        expense_case_id: str,
        authorization: Annotated[str | None, Header()] = None,
    ) -> dict[str, Any]:
        actor = authenticator.authenticate_bearer(authorization)
        snap = await repo.get_case_snapshot(expense_case_id)
        if snap is None:
            raise ResourceNotFoundError(f"ExpenseCase '{expense_case_id}' not found")
        if actor.role == UserRole.SUBMITTER and snap.case.submitter_user_id != actor.user_id:
            raise AuthorizationError("Submitter cannot view audit trail of another employee's case")
        events = await repo.list_audit_events(expense_case_id)
        return {
            "items": [
                {
                    "audit_event_id": ev.audit_event_id,
                    "action_name": ev.action_name,
                    "actor_user_id": ev.actor_user_id,
                    "actor_role": ev.actor_role,
                    "metadata": ev.metadata,
                    "occurred_at": ev.occurred_at,
                }
                for ev in events
            ]
        }

    @router.get("/admin/dba-health")
    async def get_dba_health(
        authorization: Annotated[str | None, Header()] = None,
    ) -> dict[str, Any]:
        actor = authenticator.authenticate_bearer(authorization)
        if actor.role != UserRole.ADMIN:
            raise AuthorizationError("DBA health metrics require ADMIN role")
        pool = getattr(repo, "_read_pool", None) or getattr(repo, "_pool", None)
        if pool is None:
            return {
                "backend": "memory",
                "xid_age": 0,
                "wraparound_pct": 0.0,
                "tables": [],
                "indexes": [],
            }
        async with pool.connection() as conn, conn.cursor() as cur:
            xid = await (
                await cur.execute("SELECT xid_age, wraparound_pct FROM v_dba_xid_wraparound_risk")
            ).fetchone()
            tables = await (
                await cur.execute(
                    "SELECT table_name, n_live_tup, n_dead_tup, dead_tuple_pct, n_tup_hot_upd "
                    "FROM v_dba_table_bloat_and_vacuum LIMIT 10"
                )
            ).fetchall()
            indexes = await (
                await cur.execute(
                    "SELECT table_name, index_name, idx_scan, index_size "
                    "FROM v_dba_index_usage LIMIT 10"
                )
            ).fetchall()
        return {
            "backend": "postgres",
            "xid_age": int(xid["xid_age"]) if xid else 0,
            "wraparound_pct": float(xid["wraparound_pct"]) if xid else 0.0,
            "tables": [dict(r) for r in tables],
            "indexes": [dict(r) for r in indexes],
        }

    @router.get("/admin/soc-events")
    async def list_soc_security_events(
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
        authorization: Annotated[str | None, Header()] = None,
    ) -> dict[str, Any]:
        actor = authenticator.authenticate_bearer(authorization)
        if actor.role != UserRole.ADMIN:
            raise AuthorizationError("SOC security event feed requires ADMIN role")
        return {"items": DEFAULT_SOC_LOGGER.list_recent(limit=limit)}

    @router.post("/events/ticket")
    async def create_sse_ticket(
        authorization: Annotated[str | None, Header()] = None,
    ) -> dict[str, Any]:
        actor = authenticator.authenticate_bearer(authorization)
        return {"ticket": sse_tickets.issue(actor.user_id), "ttl_seconds": 30}

    @router.get("/events/stream")
    async def stream_portal_events(
        request: Request,
        ticket: Annotated[str | None, Query()] = None,
        once: Annotated[bool, Query()] = False,
        authorization: Annotated[str | None, Header()] = None,
    ) -> StreamingResponse:
        if ticket is not None:
            sse_tickets.consume(ticket)
        else:
            authenticator.authenticate_bearer(authorization)

        async def _event_gen() -> AsyncIterator[str]:
            last_sig = ""
            while True:
                if await request.is_disconnected():
                    break
                summary = await summary_cache.get_or_refresh(repo.get_spend_summary)
                sig = json.dumps(summary, sort_keys=True)
                if sig != last_sig:
                    last_sig = sig
                    yield f"event: summary\ndata: {sig}\n\n"
                else:
                    yield ": keepalive\n\n"
                if once:
                    break
                await asyncio.sleep(3.0)

        return StreamingResponse(
            _event_gen(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    return router
