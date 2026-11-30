"""HMAC-signed HTTP webhook adapter dispatching OutboxEvents to n8n workflows."""

import hashlib
import hmac
import json

import httpx

from receiptflow.domain.entities import OutboxEvent
from receiptflow.domain.enums import OutboxEventType
from receiptflow.domain.exceptions import ExternalDependencyError


class HttpN8nWebhookAdapter:
    """Delivers idempotent outbox payloads to n8n Sheets sync or notification workflows."""

    def __init__(
        self,
        *,
        approved_sync_url: str,
        change_request_url: str,
        webhook_secret: str | None = None,
        timeout_seconds: float = 10.0,
        http_client: httpx.Client | None = None,
    ) -> None:
        self._sync_url = approved_sync_url
        self._change_url = change_request_url
        self._secret = webhook_secret
        self._client = http_client or httpx.Client(timeout=timeout_seconds)

    def dispatch_event(self, event: OutboxEvent) -> str | None:
        """POST signed JSON event to n8n returning executionId if supplied."""
        target_url = (
            self._sync_url
            if event.event_type == OutboxEventType.CASE_APPROVED_FOR_SYNC
            else self._change_url
        )
        body_bytes = json.dumps(
            event.payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            "Idempotency-Key": event.idempotency_key,
            "X-ReceiptFlow-Event-Type": event.event_type.value,
        }
        if self._secret:
            digest = hmac.new(self._secret.encode("utf-8"), body_bytes, hashlib.sha256).hexdigest()
            headers["X-ReceiptFlow-Signature"] = f"sha256={digest}"

        try:
            response = self._client.post(target_url, content=body_bytes, headers=headers)
        except httpx.HTTPError as exc:
            raise ExternalDependencyError(f"n8n webhook network failure: {exc}") from exc

        if not response.is_success:
            raise ExternalDependencyError(
                f"n8n webhook returned HTTP {response.status_code}",
                retryable=response.status_code >= 500 or response.status_code == 429,
            )

        try:
            resp_json = dict(response.json())
            exec_id = resp_json.get("executionId")
            return str(exec_id) if exec_id is not None else None
        except ValueError:
            return None
