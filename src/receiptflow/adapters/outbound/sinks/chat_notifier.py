"""Outbound Chat Notification sink (Slack, Microsoft Teams, Telegram) plus composite wrapper."""

import logging
from typing import Any

import httpx

from receiptflow.domain.entities import OutboxEvent
from receiptflow.domain.enums import OutboxEventType
from receiptflow.ports.automation import AsyncSyncSinkPort, SinkDispatchResult

logger = logging.getLogger(__name__)


def build_chat_payload(
    provider: str, event: OutboxEvent, *, public_portal_url: str
) -> dict[str, Any]:
    """Format human-readable workflow alert payload for Slack, Teams, or Telegram."""
    base_url = public_portal_url.rstrip("/")
    case_code = str(event.payload.get("case_code") or event.expense_case_id[:8])
    total = event.payload.get("total_cost") or event.payload.get("base_total_cost_vnd") or "N/A"
    seller = event.payload.get("seller") or "Unknown Seller"
    portal_link = f"{base_url}/finance"

    if event.event_type == OutboxEventType.CASE_APPROVED_FOR_SYNC:
        title = f"[ReceiptFlow] Approved: {case_code}"
        body = f"Seller: {seller} | Amount: {total} | View: {portal_link}"
    else:
        reason = event.payload.get("change_request_message") or "Replacement receipt requested"
        title = f"[ReceiptFlow] Changes Requested: {case_code}"
        body = f"Reason: {reason} | View: {base_url}/"

    if provider == "teams":
        return {
            "@type": "MessageCard",
            "@context": "http://schema.org/extensions",
            "summary": title,
            "themeColor": "1A1919",
            "title": title,
            "text": body,
        }
    if provider == "telegram":
        return {"text": f"{title}\n{body}"}
    return {"text": f"*{title}*\n{body}"}


class ChatNotificationAdapter:
    """Posts non-blocking Outbox workflow alerts to Slack, Teams, or Telegram webhooks."""

    def __init__(
        self,
        *,
        provider: str,
        webhook_url: str,
        public_portal_url: str = "http://localhost:8000",
        timeout_seconds: float = 5.0,
        async_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._provider = provider.lower()
        self._webhook_url = webhook_url
        self._portal_url = public_portal_url
        self._timeout = timeout_seconds
        self._client = async_client

    async def notify_event(self, event: OutboxEvent) -> bool:
        """Deliver chat alert returning True on 2xx without failing accounting sync."""
        if self._provider == "none" or not self._webhook_url:
            return False
        payload = build_chat_payload(self._provider, event, public_portal_url=self._portal_url)
        try:
            if self._client is not None:
                resp = await self._client.post(self._webhook_url, json=payload)
            else:
                async with httpx.AsyncClient(timeout=self._timeout) as client:
                    resp = await client.post(self._webhook_url, json=payload)
            return 200 <= resp.status_code < 300
        except Exception as exc:
            logger.warning("Non-fatal chat notification failure (%s): %s", self._provider, exc)
            return False


class CompositeSyncSinkAdapter:
    """Executes primary accounting sync sink followed by non-fatal chat notification."""

    def __init__(
        self,
        *,
        primary: AsyncSyncSinkPort,
        notifier: ChatNotificationAdapter | None = None,
    ) -> None:
        self._primary = primary
        self._notifier = notifier

    async def dispatch_event_async(self, event: OutboxEvent) -> SinkDispatchResult:
        """Deliver OutboxEvent to primary sink then fan out non-fatal chat alert."""
        result = await self._primary.dispatch_event_async(event)
        if self._notifier is not None:
            await self._notifier.notify_event(event)
        return result
