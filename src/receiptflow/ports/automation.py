"""Outbound n8n automation webhook port protocol."""

from typing import Protocol

from receiptflow.domain.entities import OutboxEvent


class AutomationWebhookPort(Protocol):
    """Dispatches transactional outbox events to n8n workflows."""

    def dispatch_event(self, event: OutboxEvent) -> str | None:
        """POST signed webhook payload to n8n returning execution reference if provided."""
