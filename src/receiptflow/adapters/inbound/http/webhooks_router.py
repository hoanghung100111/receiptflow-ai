"""FastAPI router handling HMAC-verified inbound n8n automation callbacks."""

from dataclasses import asdict
from typing import Annotated, Any

from fastapi import APIRouter, Header, Request
from pydantic import ValidationError

from receiptflow.adapters.inbound.http.schemas import N8nSyncCallbackRequest
from receiptflow.domain.exceptions import ValidationDomainError
from receiptflow.ports.driving import SyncWorkflowDrivingPort
from receiptflow.ports.security import AuthenticatorPort


def build_webhooks_router(
    *,
    sync_port: SyncWorkflowDrivingPort,
    authenticator: AuthenticatorPort,
) -> APIRouter:
    """Create FastAPI router receiving signed n8n Google Sheets callbacks."""
    router = APIRouter(prefix="/v1/webhooks/n8n", tags=["webhooks"])

    @router.post("/sync-callback")
    async def receive_sync_callback(
        request: Request,
        x_receiptflow_signature: Annotated[str | None, Header()] = None,
    ) -> dict[str, Any]:
        raw_body = await request.body()
        authenticator.verify_webhook_signature(raw_body, x_receiptflow_signature)
        try:
            parsed = N8nSyncCallbackRequest.model_validate_json(raw_body)
        except ValidationError as exc:
            raise ValidationDomainError("Invalid n8n callback JSON schema") from exc

        record = sync_port.handle_n8n_sync_callback(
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
