"""FastAPI correlation-ID middleware plus RFC 9457 application/problem+json error mappers."""

from collections.abc import Awaitable, Callable

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from opentelemetry import trace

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


def register_middleware_and_handlers(
    app: FastAPI,
    *,
    problem_type_base_uri: str = "https://receiptflow.internal/errors",
    rate_limit_retry_after_seconds: int = 60,
) -> None:
    """Attach X-Request-ID propagation middleware plus RFC 9457 error handlers."""
    base_uri = problem_type_base_uri.rstrip("/")
    retry_after_value = str(rate_limit_retry_after_seconds)

    @app.middleware("http")
    async def attach_correlation_id(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        corr_id = request.headers.get("X-Request-ID") or generate_uuid7()
        request.state.correlation_id = corr_id
        response = await call_next(request)
        response.headers["X-Request-ID"] = corr_id
        return response

    @app.exception_handler(ReceiptFlowError)
    async def handle_domain_error(request: Request, exc: ReceiptFlowError) -> JSONResponse:
        status_code, title = _map_status_and_title(exc)
        corr_id = getattr(request.state, "correlation_id", "")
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
