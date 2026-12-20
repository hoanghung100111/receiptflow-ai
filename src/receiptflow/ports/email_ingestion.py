"""Port protocol decoupling email invoice ingestion from IMAP or Gmail/Graph providers."""

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class IncomingEmailAttachment:
    """Single invoice attachment extracted from an inbound vendor email."""

    filename: str
    mime_type: str
    content_bytes: bytes


@dataclass(frozen=True)
class IncomingInvoiceEmail:
    """Inbound vendor email payload containing one or more invoice attachments."""

    message_id: str
    sender_email: str
    subject: str
    attachments: tuple[IncomingEmailAttachment, ...]


class EmailInboxPort(Protocol):
    """Outbound port fetching unseen vendor invoice emails from a dedicated mailbox."""

    def fetch_unseen_emails(self, *, limit: int = 20) -> tuple[IncomingInvoiceEmail, ...]:
        """Fetch up to limit unseen emails containing candidate invoice attachments."""

    def mark_processed(self, message_id: str) -> None:
        """Mark an ingested email as processed so it is not re-fetched."""
