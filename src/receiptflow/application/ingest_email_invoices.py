"""Use case ingesting AP vendor bills from a dedicated mailbox into ReceiptFlow cases."""

import hashlib
import logging
import uuid
from dataclasses import dataclass

from receiptflow.domain.enums import UserRole
from receiptflow.domain.value_objects import AuthenticatedActor
from receiptflow.ports.async_driving import AsyncCaseSubmissionDrivingPort
from receiptflow.ports.email_ingestion import (
    EmailInboxPort,
    IncomingEmailAttachment,
    IncomingInvoiceEmail,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class EmailIngestionBatchReport:
    """Summary metrics emitted after draining one batch of vendor invoice emails."""

    emails_scanned: int
    cases_created: int
    skipped_no_attachment: int
    failed_count: int


def _select_best_attachment(
    attachments: tuple[IncomingEmailAttachment, ...],
) -> IncomingEmailAttachment | None:
    """Prefer deterministic GDT e-invoice XML over PDF or raster images when bundled."""
    if not attachments:
        return None
    for att in attachments:
        if att.filename.lower().endswith(".xml") or "xml" in att.mime_type.lower():
            return att
    for att in attachments:
        if att.filename.lower().endswith(".pdf") or "pdf" in att.mime_type.lower():
            return att
    return attachments[0]


def _email_actor(sender_email: str) -> AuthenticatedActor:
    user_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"receiptflow:email:{sender_email.lower()}"))
    return AuthenticatedActor(user_id=user_id, role=UserRole.SUBMITTER)


class IngestEmailInvoicesUseCase:
    """Drains unseen vendor invoice emails creating idempotent AP_VENDOR_BILL ExpenseCases."""

    def __init__(
        self,
        *,
        inbox: EmailInboxPort,
        submission_port: AsyncCaseSubmissionDrivingPort,
    ) -> None:
        self._inbox = inbox
        self._submission = submission_port

    async def ingest_batch(self, *, limit: int = 20) -> EmailIngestionBatchReport:
        """Fetch unseen emails, submit primary attachment idempotently, mark processed."""
        emails = self._inbox.fetch_unseen_emails(limit=limit)
        created = 0
        skipped = 0
        failed = 0

        for item in emails:
            best = _select_best_attachment(item.attachments)
            if best is None:
                skipped += 1
                continue
            try:
                await self._ingest_single(item, best)
                self._inbox.mark_processed(item.message_id)
                created += 1
            except Exception:
                failed += 1
                logger.exception("Failed ingesting vendor email '%s'", item.message_id)

        return EmailIngestionBatchReport(
            emails_scanned=len(emails),
            cases_created=created,
            skipped_no_attachment=skipped,
            failed_count=failed,
        )

    async def _ingest_single(
        self, item: IncomingInvoiceEmail, attachment: IncomingEmailAttachment
    ) -> None:
        msg_hash = hashlib.sha256(item.message_id.encode("utf-8")).hexdigest()[:24]
        idem_key = f"email:{msg_hash}"
        purpose = f"[AP Email] {item.subject}"[:240]
        description = f"Ingested from {item.sender_email} ({attachment.filename})"
        await self._submission.submit_new_case(
            actor=_email_actor(item.sender_email),
            image_bytes=attachment.content_bytes,
            mime_type=attachment.mime_type,
            purpose=purpose,
            description=description,
            category_code="AP_VENDOR_BILL",
            idempotency_key=idem_key,
        )
