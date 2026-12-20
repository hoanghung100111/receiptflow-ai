"""Outbound accounting sink plus n8n automation webhook port protocol."""

from dataclasses import dataclass
from typing import Protocol

from receiptflow.domain.entities import OutboxEvent


@dataclass(frozen=True)
class SinkDispatchResult:
    """Outcome emitted after delivering an OutboxEvent to an external sink."""

    target_system: str
    external_row_ref: str | None = None
    execution_id: str | None = None
    is_direct_final_sync: bool = False


class AsyncSyncSinkPort(Protocol):
    """Non-blocking sink port supporting Direct Google Sheets or optional n8n webhooks."""

    async def dispatch_event_async(self, event: OutboxEvent) -> SinkDispatchResult:
        """Deliver OutboxEvent asynchronously returning sink reconciliation metadata."""
