"""FastAPI observability router exposing liveness, DB readiness, Prometheus /metrics, RCA."""

from collections.abc import Awaitable, Callable
from dataclasses import asdict
from typing import Any

from fastapi import APIRouter, Response
from fastapi.responses import JSONResponse

from receiptflow.adapters.outbound.observability.otel_prometheus_telemetry import (
    OtelPrometheusTelemetryAdapter,
)
from receiptflow.domain.incident_diagnostician import IncidentDiagnostician, SloPolicy


def build_ops_router(
    *,
    environment: str,
    service_role: str,
    active_pipeline: str,
    telemetry_adapter: OtelPrometheusTelemetryAdapter,
    slo_policy: SloPolicy,
    readiness_check: Callable[[], Awaitable[bool]] | None = None,
) -> APIRouter:
    """Create liveness, live DB readiness, Prometheus /metrics, /ops/diagnostics endpoints."""
    router = APIRouter(tags=["observability"])
    diagnostician = IncidentDiagnostician(slo_policy)

    @router.get("/health")
    @router.get("/health/live")
    async def liveness_probe() -> dict[str, str]:
        return {
            "status": "ok",
            "environment": environment,
            "service_role": service_role,
            "active_pipeline": active_pipeline,
        }

    @router.get("/ready")
    @router.get("/health/ready")
    async def readiness_probe() -> JSONResponse:
        db_ok = await readiness_check() if readiness_check is not None else True
        status_code = 200 if db_ok else 503
        return JSONResponse(
            status_code=status_code,
            content={"status": "ready" if db_ok else "degraded", "environment": environment},
        )

    @router.get("/metrics", include_in_schema=False)
    async def prometheus_metrics() -> Response:
        body = telemetry_adapter.render_prometheus_metrics()
        return Response(
            content=body,
            media_type="text/plain; version=0.0.4; charset=utf-8",
            headers={"Cache-Control": "no-store"},
        )

    @router.get("/ops/diagnostics")
    async def aiops_diagnostics() -> JSONResponse:
        snap = telemetry_adapter.aggregator.snapshot(
            latency_threshold_ms=slo_policy.latency_threshold_ms
        )
        diagnosis = diagnostician.diagnose(snap)
        payload: dict[str, Any] = {
            "environment": environment,
            "active_pipeline": active_pipeline,
            "diagnosis": asdict(diagnosis),
            "telemetry": asdict(snap),
        }
        return JSONResponse(content=payload, headers={"Cache-Control": "no-store"})

    return router
