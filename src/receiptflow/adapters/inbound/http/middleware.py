"""FastAPI correlation-ID middleware plus domain exception HTTP status mappers."""

import uuid
from collections.abc import Awaitable, Callable

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse

from receiptflow.domain.exceptions import (
    AuthenticationError,
    AuthorizationError,
    ConflictDomainError,
    ExternalDependencyError,
    InvalidStateTransitionError,
    RateLimitExceededError,
    ReceiptFlowError,
    ResourceNotFoundError,
    ValidationDomainError,
)


def register_middleware_and_handlers(app: FastAPI) -> None:
    """Attach X-Request-ID propagation middleware plus typed error handlers."""

    @app.middleware("http")
    async def attach_correlation_id(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        corr_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
        request.state.correlation_id = corr_id
        response = await call_next(request)
        response.headers["X-Request-ID"] = corr_id
        return response

    @app.exception_handler(ReceiptFlowError)
    async def handle_domain_error(request: Request, exc: ReceiptFlowError) -> JSONResponse:
        status_code = _map_status_code(exc)
        corr_id = getattr(request.state, "correlation_id", "")
        headers = {"Retry-After": "60"} if isinstance(exc, RateLimitExceededError) else {}
        return JSONResponse(
            status_code=status_code,
            headers=headers,
            content={
                "error_code": exc.error_code,
                "detail": str(exc),
                "correlation_id": corr_id,
            },
        )


def _map_status_code(exc: ReceiptFlowError) -> int:
    if isinstance(exc, ValidationDomainError):
        return 400
    if isinstance(exc, AuthenticationError):
        return 401
    if isinstance(exc, AuthorizationError):
        return 403
    if isinstance(exc, ResourceNotFoundError):
        return 404
    if isinstance(exc, (ConflictDomainError, InvalidStateTransitionError)):
        return 409
    if isinstance(exc, RateLimitExceededError):
        return 429
    if isinstance(exc, ExternalDependencyError):
        return 502
    return 500
