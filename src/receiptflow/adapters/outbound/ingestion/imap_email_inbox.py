"""Stdlib IMAP4_SSL adapter fetching unseen vendor invoice attachments (XML, PDF, images)."""

import email
import imaplib
from collections.abc import Sequence
from email.header import decode_header
from email.message import Message

from receiptflow.ports.email_ingestion import IncomingEmailAttachment, IncomingInvoiceEmail

_ALLOWED_EXTENSIONS: frozenset[str] = frozenset(
    {".xml", ".pdf", ".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif"}
)


def _decode_mime_header(raw: str | None) -> str:
    if not raw:
        return ""
    parts: list[str] = []
    for chunk, charset in decode_header(raw):
        if isinstance(chunk, bytes):
            parts.append(chunk.decode(charset or "utf-8", errors="replace"))
        else:
            parts.append(str(chunk))
    return "".join(parts).strip()


class ImapEmailInboxAdapter:
    """Connects to an IMAP4_SSL mailbox extracting GDT XML, PDF, or image attachments."""

    def __init__(
        self,
        *,
        host: str,
        username: str,
        password: str,
        mailbox: str = "INBOX",
        port: int = 993,
    ) -> None:
        self._host = host
        self._username = username
        self._password = password
        self._mailbox = mailbox
        self._port = port
        self._msg_uid_map: dict[str, bytes] = {}

    def fetch_unseen_emails(self, *, limit: int = 20) -> tuple[IncomingInvoiceEmail, ...]:
        """Fetch unseen emails carrying supported invoice attachments."""
        results: list[IncomingInvoiceEmail] = []
        with imaplib.IMAP4_SSL(self._host, self._port) as conn:
            conn.login(self._username, self._password)
            conn.select(self._mailbox)
            status, data = conn.search(None, "UNSEEN")
            if status != "OK" or not data or not data[0]:
                return ()
            msg_nums = data[0].split()[:limit]
            for num in msg_nums:
                f_status, msg_data = conn.fetch(num, "(BODY.PEEK[])")
                if f_status != "OK" or not msg_data:
                    continue
                raw_bytes = self._extract_raw_bytes(msg_data)
                if raw_bytes is None:
                    continue
                parsed = email.message_from_bytes(raw_bytes)
                attachments = self._extract_attachments(parsed)
                if not attachments:
                    continue
                msg_id = (parsed.get("Message-ID") or num.decode("ascii")).strip()
                self._msg_uid_map[msg_id] = num
                results.append(
                    IncomingInvoiceEmail(
                        message_id=msg_id,
                        sender_email=_decode_mime_header(parsed.get("From")),
                        subject=_decode_mime_header(parsed.get("Subject")) or "Vendor Invoice",
                        attachments=attachments,
                    )
                )
        return tuple(results)

    def mark_processed(self, message_id: str) -> None:
        """Flag ingested email as Seen inside the IMAP mailbox."""
        num = self._msg_uid_map.pop(message_id, None)
        if num is None:
            return
        with imaplib.IMAP4_SSL(self._host, self._port) as conn:
            conn.login(self._username, self._password)
            conn.select(self._mailbox)
            conn.store(num.decode("ascii"), "+FLAGS", "\\Seen")

    @staticmethod
    def _extract_raw_bytes(msg_data: Sequence[object]) -> bytes | None:
        for item in msg_data:
            if isinstance(item, tuple) and len(item) >= 2 and isinstance(item[1], bytes):
                return item[1]
        return None

    @staticmethod
    def _extract_attachments(msg: Message) -> tuple[IncomingEmailAttachment, ...]:
        found: list[IncomingEmailAttachment] = []
        for part in msg.walk():
            if part.get_content_maintype() == "multipart":
                continue
            filename = _decode_mime_header(part.get_filename())
            if not filename:
                continue
            lower = filename.lower()
            if not any(lower.endswith(ext) for ext in _ALLOWED_EXTENSIONS):
                continue
            payload = part.get_payload(decode=True)
            if isinstance(payload, bytes) and payload:
                mime = part.get_content_type() or "application/octet-stream"
                found.append(
                    IncomingEmailAttachment(
                        filename=filename, mime_type=mime, content_bytes=payload
                    )
                )
        return tuple(found)
