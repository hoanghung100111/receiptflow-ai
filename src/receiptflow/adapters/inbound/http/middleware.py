"""FastAPI correlation-ID middleware plus RFC 9457 application/problem+json error mappers."""

from collections.abc import Awaitable, Callable

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from opentelemetry import trace

from receiptflow.adapters.outbound.observability.soc_security_logger import (
    DEFAULT_SOC_LOGGER,
    SocSecurityLogger,
)
from receiptflow.domain.exceptions import (
    AuthenticationError,
    AuthorizationError,
    ConflictDomainError,
    DatasetPolicyViolationError,
    ExternalDependencyError,
    InvalidStateTransitionError,
    RateLimitExceededError,
    ReceiptFlowError,
    ResourceNotFoundError,
    ValidationDomainError,
)
from receiptflow.domain.identifiers import generate_uuid7

_CSP_POLICY = (
    "default-src 'self'; img-src 'self' data: blob:; "
    "style-src 'self' 'unsafe-inline'; script-src 'self'; "
    "connect-src 'self'; frame-ancestors 'none'; base-uri 'self'"
)


def register_middleware_and_handlers(
    app: FastAPI,
    *,
    problem_type_base_uri: str = "https://receiptflow.internal/errors",
    rate_limit_retry_after_seconds: int = 60,
    soc_logger: SocSecurityLogger = DEFAULT_SOC_LOGGER,
) -> None:
    """Attach security headers, X-Request-ID, SOC alerting, RFC 9457 handlers."""
    base_uri = problem_type_base_uri.rstrip("/")
    retry_after_value = str(rate_limit_retry_after_seconds)

    @app.middleware("http")
    async def attach_correlation_id_and_security_headers(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        corr_id = request.headers.get("X-Request-ID") or generate_uuid7()
        request.state.correlation_id = corr_id
        response = await call_next(request)
        response.headers["X-Request-ID"] = corr_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Permissions-Policy"] = "camera=(self), microphone=(), geolocation=()"
        response.headers["Content-Security-Policy"] = _CSP_POLICY
        if request.url.path.startswith("/v1/"):
            response.headers.setdefault("Cache-Control", "no-store")
        return response

    @app.exception_handler(ReceiptFlowError)
    async def handle_domain_error(request: Request, exc: ReceiptFlowError) -> JSONResponse:
        status_code, title = _map_status_and_title(exc)
        corr_id = getattr(request.state, "correlation_id", "")
        source_ip = request.client.host if request.client else "unknown"
        if status_code in (401, 403, 429):
            event_map = {
                401: ("AUTH_FAILURE", "MEDIUM"),
                403: ("AUTHZ_DENIED", "HIGH"),
                429: ("RATE_LIMIT_TRIGGERED", "HIGH"),
            }
            ev_type, sev = event_map[status_code]
            soc_logger.emit(
                event_type=ev_type,
                severity=sev,  # type: ignore[arg-type]
                path=request.url.path,
                source_ip=source_ip,
                correlation_id=corr_id,
                detail=str(exc),
            )
        headers = (
            {"Retry-After": retry_after_value} if isinstance(exc, RateLimitExceededError) else {}
        )
        span = trace.get_current_span()
        ctx = span.get_span_context() if span else None
        trace_id = f"{ctx.trace_id:032x}" if (ctx and ctx.is_valid) else ""

        return JSONResponse(
            status_code=status_code,
            headers=headers,
            media_type="application/problem+json",
            content={
                "type": f"{base_uri}/{exc.error_code.lower()}",
                "title": title,
                "status": status_code,
                "detail": str(exc),
                "instance": request.url.path,
                "error_code": exc.error_code,
                "correlation_id": corr_id,
                "trace_id": trace_id,
            },
        )

    @app.exception_handler(Exception)
    async def handle_unhandled_error(request: Request, exc: Exception) -> JSONResponse:
        corr_id = getattr(request.state, "correlation_id", "")
        source_ip = request.client.host if request.client else "unknown"
        soc_logger.emit(
            event_type="UNHANDLED_SERVER_ERROR",
            severity="CRITICAL",
            path=request.url.path,
            source_ip=source_ip,
            correlation_id=corr_id,
            detail=type(exc).__name__,
        )
        return JSONResponse(
            status_code=500,
            media_type="application/problem+json",
            content={
                "type": f"{base_uri}/internal_error",
                "title": "Internal Server Error",
                "status": 500,
                "detail": "An unexpected internal error occurred.",
                "instance": request.url.path,
                "error_code": "INTERNAL_ERROR",
                "correlation_id": corr_id,
            },
        )


def _map_status_and_title(exc: ReceiptFlowError) -> tuple[int, str]:
    if isinstance(exc, ValidationDomainError):
        return 400, "Validation Error"
    if isinstance(exc, AuthenticationError):
        return 401, "Unauthorized"
    if isinstance(exc, (AuthorizationError, DatasetPolicyViolationError)):
        return 403, "Forbidden"
    if isinstance(exc, ResourceNotFoundError):
        return 404, "Resource Not Found"
    if isinstance(exc, (ConflictDomainError, InvalidStateTransitionError)):
        return 409, "Conflict"
    if isinstance(exc, RateLimitExceededError):
        return 429, "Too Many Requests"
    if isinstance(exc, ExternalDependencyError):
        return 502, "Upstream Dependency Error"
    return 500, "Internal Server Error"
