"""FastAPI router handling anti-replay HMAC-verified inbound automation callbacks."""

from dataclasses import asdict
from typing import Annotated, Any

from fastapi import APIRouter, Header, Request
from pydantic import ValidationError

from receiptflow.adapters.inbound.http.schemas import N8nSyncCallbackRequest
from receiptflow.domain.exceptions import ValidationDomainError
from receiptflow.ports.async_driving import AsyncSyncWorkflowDrivingPort
from receiptflow.ports.security import AuthenticatorPort


def build_webhooks_router(
    *,
    sync_port: AsyncSyncWorkflowDrivingPort,
    authenticator: AuthenticatorPort,
) -> APIRouter:
    """Create async FastAPI router receiving signed n8n Google Sheets callbacks."""
    router = APIRouter(prefix="/v1/webhooks/n8n", tags=["webhooks"])

    @router.post("/sync-callback")
    async def receive_sync_callback(
        request: Request,
        x_receiptflow_signature: Annotated[str | None, Header()] = None,
        x_receiptflow_signature_v2: Annotated[str | None, Header()] = None,
        x_receiptflow_timestamp: Annotated[str | None, Header()] = None,
    ) -> dict[str, Any]:
        raw_body = await request.body()
        authenticator.verify_webhook_signature(
            raw_body,
            x_receiptflow_signature,
            timestamp_header=x_receiptflow_timestamp,
            signature_v2_header=x_receiptflow_signature_v2,
        )
        try:
            parsed = N8nSyncCallbackRequest.model_validate_json(raw_body)
        except ValidationError as exc:
            raise ValidationDomainError("Invalid n8n callback JSON schema") from exc

        record = await sync_port.handle_n8n_sync_callback(
            expense_case_id=parsed.expense_case_id,
            submission_version_id=parsed.submission_version_id,
            idempotency_key=parsed.idempotency_key,
            succeeded=parsed.succeeded,
            external_row_ref=parsed.external_row_ref,
            n8n_execution_id=parsed.n8n_execution_id,
            error_detail=parsed.error_detail,
        )
        return asdict(record)

    return router
