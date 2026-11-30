"""FastAPI observability router exposing health probes, Prometheus metrics, AIOps RCA."""

from dataclasses import asdict
from typing import Any

from fastapi import APIRouter, Response
from fastapi.responses import JSONResponse, PlainTextResponse

from receiptflow.domain.incident_diagnostician import IncidentDiagnostician, SloPolicy
from receiptflow.domain.telemetry_aggregator import TelemetryAggregator


def build_ops_router(
    *,
    environment: str,
    service_role: str,
    active_pipeline: str,
    telemetry: TelemetryAggregator,
    slo_policy: SloPolicy,
) -> APIRouter:
    """Create health, readiness, Prometheus /metrics, /ops/diagnostics endpoints."""
    router = APIRouter(tags=["observability"])
    diagnostician = IncidentDiagnostician(slo_policy)

    @router.get("/health")
    def liveness_probe() -> dict[str, str]:
        return {
            "status": "ok",
            "environment": environment,
            "service_role": service_role,
            "active_pipeline": active_pipeline,
        }

    @router.get("/ready")
    def readiness_probe() -> dict[str, str]:
        return {"status": "ready", "environment": environment}

    @router.get("/metrics", include_in_schema=False)
    def prometheus_metrics() -> Response:
        body = telemetry.render_prometheus(slo_policy)
        return PlainTextResponse(
            content=body,
            media_type="text/plain; version=0.0.4; charset=utf-8",
            headers={"Cache-Control": "no-store"},
        )

    @router.get("/ops/diagnostics")
    def aiops_diagnostics() -> JSONResponse:
        snap = telemetry.snapshot(latency_threshold_ms=slo_policy.latency_threshold_ms)
        diagnosis = diagnostician.diagnose(snap)
        payload: dict[str, Any] = {
            "environment": environment,
            "active_pipeline": active_pipeline,
            "diagnosis": asdict(diagnosis),
            "telemetry": asdict(snap),
        }
        return JSONResponse(content=payload, headers={"Cache-Control": "no-store"})

    return router
