"""Role-gated FastAPI router powering Auth Me, Finance Analytics, System Admin Console."""

from collections.abc import Awaitable, Callable
from dataclasses import asdict
from decimal import Decimal
from typing import Annotated, Any

from fastapi import APIRouter, Header, Query

from receiptflow.adapters.outbound.observability.otel_prometheus_telemetry import (
    OtelPrometheusTelemetryAdapter,
)
from receiptflow.domain.enums import CaseProcessingStatus, UserRole
from receiptflow.domain.exceptions import AuthorizationError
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

        page = await repo.list_cases_page(limit=200)
        status_counts: dict[str, int] = {}
        category_totals: dict[str, Decimal] = {}
        total_approved_vnd = Decimal("0")
        total_pending_vnd = Decimal("0")
        stp_auto_approved_count = 0
        risk_flagged_count = 0
        edited_reviews = 0
        total_reviews = 0

        for item in page.items:
            st = item.processing_status.value
            status_counts[st] = status_counts.get(st, 0) + 1
            snap = await repo.get_case_snapshot(item.expense_case_id)
            if snap is None or not snap.versions:
                continue
            latest_vid = snap.versions[-1].submission_version_id
            run = snap.extraction_runs.get(latest_vid)
            dec = snap.review_decisions.get(latest_vid)
            if run and run.risk_flags:
                risk_flagged_count += 1
            if dec is not None:
                total_reviews += 1
                if dec.edited_fields:
                    edited_reviews += 1
                if dec.reviewer_user_id == "SYSTEM_STP_AUTO":
                    stp_auto_approved_count += 1
            amount_vnd = (
                dec.base_total_cost_vnd
                if (dec and dec.base_total_cost_vnd is not None)
                else (run.base_total_cost_vnd if run and run.base_total_cost_vnd else Decimal("0"))
            )
            cat = item.category_code or "GENERAL"
            category_totals[cat] = category_totals.get(cat, Decimal("0")) + amount_vnd
            if item.processing_status == CaseProcessingStatus.APPROVED:
                total_approved_vnd += amount_vnd
            elif item.processing_status in (
                CaseProcessingStatus.SUBMITTED,
                CaseProcessingStatus.EXTRACTING,
                CaseProcessingStatus.READY_FOR_REVIEW,
            ):
                total_pending_vnd += amount_vnd

        correction_rate = round(edited_reviews / total_reviews, 4) if total_reviews else 0.0
        return {
            "total_cases": len(page.items),
            "total_approved_vnd": str(total_approved_vnd),
            "total_pending_vnd": str(total_pending_vnd),
            "stp_auto_approved_count": stp_auto_approved_count,
            "risk_flagged_count": risk_flagged_count,
            "human_correction_rate": correction_rate,
            "status_counts": status_counts,
            "category_totals_vnd": {k: str(v) for k, v in sorted(category_totals.items())},
        }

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

    return router
