"""Unit tests for OIDC/SSO JWT, AP Email Ingestion, Chat Notification Sink, Pre-Spend Matching."""

import asyncio
import base64
import hashlib
import hmac
import json
import time
from decimal import Decimal

import httpx
import pytest
from tests.fakes import FakeAutomationWebhookAdapter, InMemoryReceiptStorageAdapter

from receiptflow.adapters.outbound.persistence.async_memory_repository import (
    AsyncInMemoryPersistenceAdapter,
)
from receiptflow.adapters.outbound.sinks.chat_notifier import (
    ChatNotificationAdapter,
    CompositeSyncSinkAdapter,
    build_chat_payload,
)
from receiptflow.adapters.security.oidc_authenticator import OidcCompositeAuthenticatorAdapter
from receiptflow.adapters.security.token_authenticator import TokenHmacAuthenticatorAdapter
from receiptflow.application.async_submit_receipt import AsyncSubmitReceiptUseCase
from receiptflow.application.ingest_email_invoices import IngestEmailInvoicesUseCase
from receiptflow.domain.entities import OutboxEvent
from receiptflow.domain.enums import OutboxEventType, OutboxStatus, RiskFlag, UserRole
from receiptflow.domain.exceptions import AuthenticationError
from receiptflow.domain.policy_engine import ExpensePolicyConfig, ExpensePolicyEngine
from receiptflow.ports.email_ingestion import IncomingEmailAttachment, IncomingInvoiceEmail


def _make_hs256_jwt(payload: dict[str, object], secret: str) -> str:
    def _b64(data: bytes) -> str:
        return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")

    h = _b64(json.dumps({"alg": "HS256", "typ": "JWT"}).encode("utf-8"))
    p = _b64(json.dumps(payload).encode("utf-8"))
    sig = hmac.new(secret.encode("utf-8"), f"{h}.{p}".encode("ascii"), hashlib.sha256).digest()
    return f"{h}.{p}.{_b64(sig)}"


def test_oidc_authenticator_verifies_hs256_jwt_groups_and_rejects_expired() -> None:
    secret = "enterprise-oidc-test-secret"
    auth = OidcCompositeAuthenticatorAdapter(
        fallback=TokenHmacAuthenticatorAdapter(allow_dev_default_tokens=False),
        oidc_enabled=True,
        issuer="https://sso.company.internal",
        audience="receiptflow-api",
        jwt_hs256_secret=secret,
        admin_groups=("corp-admins",),
        reviewer_groups=("corp-finance",),
    )

    valid_tok = _make_hs256_jwt(
        {
            "sub": "alice@company.internal",
            "iss": "https://sso.company.internal",
            "aud": "receiptflow-api",
            "exp": int(time.time()) + 300,
            "groups": ["corp-finance"],
        },
        secret,
    )
    actor = auth.authenticate_bearer(f"Bearer {valid_tok}")
    assert actor.role == UserRole.REVIEWER

    expired_tok = _make_hs256_jwt(
        {"sub": "bob@company.internal", "exp": int(time.time()) - 10},
        secret,
    )
    with pytest.raises(AuthenticationError, match="expired"):
        auth.authenticate_bearer(f"Bearer {expired_tok}")


class _FakeInbox:
    def __init__(self, emails: tuple[IncomingInvoiceEmail, ...]) -> None:
        self._emails = emails
        self.marked: list[str] = []

    def fetch_unseen_emails(self, *, limit: int = 20) -> tuple[IncomingInvoiceEmail, ...]:
        return self._emails[:limit]

    def mark_processed(self, message_id: str) -> None:
        self.marked.append(message_id)


def test_ap_email_invoice_ingestion_prefers_xml_and_is_idempotent() -> None:
    async def _run() -> None:
        db = AsyncInMemoryPersistenceAdapter()
        await db.initialize()
        storage = InMemoryReceiptStorageAdapter()
        submit_uc = AsyncSubmitReceiptUseCase(repo=db, storage=storage)
        xml_bytes = b"<?xml version='1.0'?><HDon><DLHDon/></HDon>"
        inbox = _FakeInbox(
            (
                IncomingInvoiceEmail(
                    message_id="<inv-001@vendor.vn>",
                    sender_email="billing@vendor.vn",
                    subject="Hoa don GTGT thang 12",
                    attachments=(
                        IncomingEmailAttachment("inv.pdf", "application/pdf", b"%PDF-1.4 fake"),
                        IncomingEmailAttachment("inv.xml", "application/xml", xml_bytes),
                    ),
                ),
            )
        )
        uc = IngestEmailInvoicesUseCase(inbox=inbox, submission_port=submit_uc)
        rep1 = await uc.ingest_batch()
        assert rep1.cases_created == 1
        assert inbox.marked == ["<inv-001@vendor.vn>"]

        # Re-ingesting same Message-ID must be idempotent (no duplicate ExpenseCase)
        rep2 = await uc.ingest_batch()
        assert rep2.cases_created == 1
        assert len(db.cases) == 1
        only_case = next(iter(db.cases.values()))
        assert only_case.category_code == "AP_VENDOR_BILL"

    asyncio.run(_run())


def test_chat_notifier_formats_slack_teams_telegram_and_is_non_fatal() -> None:
    event = OutboxEvent(
        outbox_event_id="ev-1",
        event_type=OutboxEventType.CASE_APPROVED_FOR_SYNC,
        expense_case_id="case-1",
        submission_version_id="ver-1",
        idempotency_key="idem-1",
        payload={"case_code": "EXP-2026-001", "seller": "Highlands", "total_cost": "185000"},
        event_status=OutboxStatus.PENDING,
        attempt_count=0,
        max_attempts=5,
        available_at="2026-12-20T00:00:00Z",
        locked_until=None,
        last_error=None,
        created_at="2026-12-20T00:00:00Z",
        dispatched_at=None,
    )
    assert (
        "EXP-2026-001"
        in build_chat_payload("slack", event, public_portal_url="https://rf.io")["text"]
    )
    assert (
        build_chat_payload("teams", event, public_portal_url="https://rf.io")["@type"]
        == "MessageCard"
    )
    assert (
        "EXP-2026-001"
        in build_chat_payload("telegram", event, public_portal_url="https://rf.io")["text"]
    )

    async def _run() -> None:
        failing_client = httpx.AsyncClient(
            transport=httpx.MockTransport(lambda _req: httpx.Response(500))
        )
        notifier = ChatNotificationAdapter(
            provider="slack",
            webhook_url="https://hooks.slack.test/services/x",
            async_client=failing_client,
        )
        primary = FakeAutomationWebhookAdapter()
        composite = CompositeSyncSinkAdapter(primary=primary, notifier=notifier)
        res = await composite.dispatch_event_async(event)
        assert res.target_system == "N8N_WEBHOOK"
        assert len(primary.dispatched) == 1
        await failing_client.aclose()

    asyncio.run(_run())


def test_prespend_two_way_budget_matching_flags_over_budget_and_escalates_tier2() -> None:
    engine = ExpensePolicyEngine(
        ExpensePolicyConfig(
            auto_approve_enabled=True,
            auto_approve_limit_vnd=Decimal("500000"),
            tier1_approval_limit_vnd=Decimal("5000000"),
            prespend_budget_tolerance_ratio=Decimal("0.05"),
        )
    )
    within = engine.evaluate(
        base_total_cost_vnd=Decimal("205000"),
        risk_flags=(),
        has_grounded_evidence=True,
        seller_present=True,
        timestamp_present=True,
        approved_report_budget_vnd=Decimal("200000"),
    )
    assert within.should_auto_approve is True
    assert within.required_approval_tier == 1
    assert RiskFlag.OVER_APPROVED_BUDGET not in within.policy_flags

    over = engine.evaluate(
        base_total_cost_vnd=Decimal("250000"),
        risk_flags=(),
        has_grounded_evidence=True,
        seller_present=True,
        timestamp_present=True,
        approved_report_budget_vnd=Decimal("200000"),
    )
    assert over.should_auto_approve is False
    assert over.required_approval_tier == 2
    assert RiskFlag.OVER_APPROVED_BUDGET in over.policy_flags
