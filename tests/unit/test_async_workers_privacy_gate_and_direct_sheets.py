"""TDD tests for Slice 4 async workers, privacy gate, fallback, direct Sheets, STP auto-approve."""

import json
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
from tests.fakes import FakeExtractionPipelineAdapter

from receiptflow.adapters.inbound.worker.async_workers import (
    AsyncExtractionWorker,
    AsyncOutboxWorker,
)
from receiptflow.adapters.outbound.ai_cloud.privacy_gate import (
    FallbackExtractionPipelineAdapter,
    PrivacyGatedPipelineAdapter,
)
from receiptflow.adapters.outbound.deterministic.zxing_qr_decoder import (
    CompositeDeterministicParserAdapter,
)
from receiptflow.adapters.outbound.persistence.async_memory_repository import (
    AsyncInMemoryPersistenceAdapter,
)
from receiptflow.adapters.outbound.sinks.direct_google_sheets import (
    DirectGoogleSheetsSyncAdapter,
)
from receiptflow.adapters.outbound.storage.local_receipt_storage import (
    LocalReceiptStorageAdapter,
)
from receiptflow.application.async_dispatch_outbox import AsyncSyncWorkflowUseCase
from receiptflow.application.async_process_extraction import AsyncProcessExtractionUseCase
from receiptflow.application.async_review_receipt import AsyncReviewReceiptUseCase
from receiptflow.application.async_submit_receipt import AsyncSubmitReceiptUseCase
from receiptflow.domain.enums import (
    CaseProcessingStatus,
    DecisionType,
    SyncStatus,
    UserRole,
)
from receiptflow.domain.exceptions import (
    AuthorizationError,
    DatasetPolicyViolationError,
)
from receiptflow.domain.identifiers import generate_uuid7
from receiptflow.domain.normalization import ReceiptFieldNormalizer
from receiptflow.domain.policy_engine import ExpensePolicyConfig, ExpensePolicyEngine
from receiptflow.domain.value_objects import (
    AuthenticatedActor,
    NormalizationLexicon,
)
from receiptflow.domain.verification import ReceiptVerificationService
from receiptflow.ports.driving import ReviewDecisionInput


def _lexicon() -> NormalizationLexicon:
    return NormalizationLexicon(
        currency_aliases={"đ": "VND", "vnd": "VND", "rm": "MYR", "myr": "MYR", "$": "USD"},
        shorthand_thousand_suffixes=("k", "nghìn"),
        total_line_keywords=("tổng thanh toán", "tổng cộng", "total"),
        subtotal_keywords=("tạm tính", "subtotal"),
        discount_keywords=("chiết khấu", "discount"),
        tax_keywords=("vat", "tax"),
        non_total_cash_keywords=("tiền khách đưa", "change"),
        seller_prefix_stopwords=("cửa hàng",),
    )


SMALL_GDT_XML = b"""<?xml version="1.0" encoding="UTF-8"?>
<HDon>
  <DLHDon>
    <TTChung><KHMSHDon>1</KHMSHDon><KHHDon>C26T</KHHDon><SHDon>0012</SHDon><NLap>2026-12-20</NLap><DVTTe>VND</DVTTe></TTChung>
    <NDHDon>
      <NBan><Ten>HIGHLANDS COFFEE</Ten><MST>0312899111</MST><DChi>Q1, HCMC</DChi></NBan>
      <TToan><TgTCThue>100000</TgTCThue><TgTThue>10000</TgTThue><TgTTTBSo>110000</TgTTTBSo></TToan>
    </NDHDon>
  </DLHDon>
  <MCCQT>M1-26-TEST-0012</MCCQT>
</HDon>
"""


@pytest.mark.asyncio
async def test_privacy_gate_blocks_external_api_and_fallback_recovers_from_primary_outage() -> None:
    failing_primary = FakeExtractionPipelineAdapter(fail_times=5, retryable=True)
    healthy_secondary = FakeExtractionPipelineAdapter(fail_times=0)
    fallback_pipe = FallbackExtractionPipelineAdapter(failing_primary, healthy_secondary)
    gated = PrivacyGatedPipelineAdapter(fallback_pipe, is_external_cloud=True)

    with pytest.raises(DatasetPolicyViolationError):
        await gated.execute_async(b"raw-bytes", "image/jpeg", allow_external_api=False)

    out = await gated.execute_async(b"raw-bytes", "image/jpeg", allow_external_api=True)
    assert out.raw_extraction.total_cost_raw == "185.000đ"


@pytest.mark.asyncio
async def test_fastpath_xml_stp_auto_approve_and_direct_google_sheets_idempotent_upsert(
    tmp_path: Path,
) -> None:
    repo = AsyncInMemoryPersistenceAdapter()
    storage = LocalReceiptStorageAdapter(root_dir=tmp_path / "receipts")
    lex = _lexicon()
    normalizer = ReceiptFieldNormalizer(lex, default_currency="VND")
    verifier = ReceiptVerificationService(lex, normalizer)
    policy = ExpensePolicyEngine(
        ExpensePolicyConfig(
            auto_approve_enabled=True,
            auto_approve_limit_vnd=Decimal("200000"),
            tier1_approval_limit_vnd=Decimal("5000000"),
        )
    )
    # Cloud pipeline would fail if called — proves XML fast-path skips Cloud AI completely!
    cloud_pipe = PrivacyGatedPipelineAdapter(FakeExtractionPipelineAdapter(fail_times=99))

    sheet_rows: list[list[str]] = [["expense_case_id", "case_code"]]

    def _sheets_handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, json={"values": [[r[0]] for r in sheet_rows]})
        if request.method == "POST" and ":append" in str(request.url):
            body = json.loads(request.content.decode("utf-8"))
            sheet_rows.append(body["values"][0])
            row_idx = len(sheet_rows)
            return httpx.Response(
                200, json={"updates": {"updatedRange": f"Expenses!A{row_idx}:L{row_idx}"}}
            )
        if request.method == "PUT":
            body = json.loads(request.content.decode("utf-8"))
            sheet_rows[-1] = body["values"][0]
            return httpx.Response(200, json={"updatedRange": "Expenses!A2:L2"})
        return httpx.Response(404)

    sheets_client = httpx.AsyncClient(transport=httpx.MockTransport(_sheets_handler))
    sheets_sink = DirectGoogleSheetsSyncAdapter(
        spreadsheet_id="sheet-123",
        access_token="token-xyz",
        http_client=sheets_client,
    )

    submit_uc = AsyncSubmitReceiptUseCase(repo, storage)
    extract_uc = AsyncProcessExtractionUseCase(
        repo=repo,
        queue=repo,
        storage=storage,
        pipeline=cloud_pipe,
        normalizer=normalizer,
        verifier=verifier,
        policy_engine=policy,
        prompt_sha256="a" * 64,
        config_sha256="b" * 64,
        deterministic_parser=CompositeDeterministicParserAdapter(),
    )
    sync_uc = AsyncSyncWorkflowUseCase(repo=repo, outbox=repo, sink=sheets_sink)

    ext_worker = AsyncExtractionWorker(
        use_case=extract_uc, queue=repo, concurrency=4, heartbeat_path=tmp_path / "hb_ext.json"
    )
    out_worker = AsyncOutboxWorker(
        use_case=sync_uc, outbox=repo, batch_size=10, heartbeat_path=tmp_path / "hb_out.json"
    )

    submitter = AuthenticatedActor(user_id=generate_uuid7(), role=UserRole.SUBMITTER)
    snap = await submit_uc.submit_new_case(
        actor=submitter,
        image_bytes=SMALL_GDT_XML,
        mime_type="application/xml",
        purpose="Tiếp khách đối tác",
        description="Hóa đơn điện tử XML",
        idempotency_key="idem-xml-001",
    )
    # Idempotency-Key returns same case without duplicating
    snap_dup = await submit_uc.submit_new_case(
        actor=submitter,
        image_bytes=SMALL_GDT_XML,
        mime_type="application/xml",
        purpose="Tiếp khách đối tác",
        description="Hóa đơn điện tử XML",
        idempotency_key="idem-xml-001",
    )
    assert snap_dup.case.expense_case_id == snap.case.expense_case_id

    processed = await ext_worker.drain_once("wrk-e1")
    assert processed == 1

    after_ext = await repo.get_case_snapshot(snap.case.expense_case_id)
    assert after_ext is not None
    assert after_ext.case.processing_status == CaseProcessingStatus.APPROVED
    assert after_ext.case.sync_status == SyncStatus.PENDING_SYNC
    run = after_ext.extraction_runs[after_ext.versions[0].submission_version_id]
    assert run.pipeline_code == "FAST_XML_1450"
    assert run.estimated_cost_usd == 0.0

    dispatched = await out_worker.drain_once("wrk-o1")
    assert dispatched == 1
    assert len(sheet_rows) == 2

    final_snap = await repo.get_case_snapshot(snap.case.expense_case_id)
    assert final_snap is not None
    assert final_snap.case.sync_status == SyncStatus.SYNCED
    assert final_snap.sync_records[0].external_row_ref == "Expenses!A2:L2"
    await sheets_client.aclose()


@pytest.mark.asyncio
async def test_async_review_enforces_four_eyes_and_approval_limit(tmp_path: Path) -> None:
    repo = AsyncInMemoryPersistenceAdapter()
    storage = LocalReceiptStorageAdapter(root_dir=tmp_path / "receipts")
    lex = _lexicon()
    normalizer = ReceiptFieldNormalizer(lex, default_currency="VND")
    verifier = ReceiptVerificationService(lex, normalizer)
    policy = ExpensePolicyEngine(ExpensePolicyConfig(auto_approve_enabled=False))

    submit_uc = AsyncSubmitReceiptUseCase(repo, storage)
    extract_uc = AsyncProcessExtractionUseCase(
        repo=repo,
        queue=repo,
        storage=storage,
        pipeline=PrivacyGatedPipelineAdapter(FakeExtractionPipelineAdapter()),
        normalizer=normalizer,
        verifier=verifier,
        policy_engine=policy,
        prompt_sha256="a" * 64,
        config_sha256="b" * 64,
        deterministic_parser=CompositeDeterministicParserAdapter(),
    )
    review_uc = AsyncReviewReceiptUseCase(repo, normalizer)

    dual_user_id = generate_uuid7()
    submitter = AuthenticatedActor(user_id=dual_user_id, role=UserRole.SUBMITTER)
    snap = await submit_uc.submit_new_case(
        actor=submitter,
        image_bytes=SMALL_GDT_XML,
        mime_type="application/xml",
        purpose="Văn phòng phẩm",
        description="Giấy in",
    )
    await extract_uc.process_next_job("wrk-1")
    ver_id = snap.versions[0].submission_version_id

    # Same user acting as REVIEWER cannot self-approve!
    self_reviewer = AuthenticatedActor(user_id=dual_user_id, role=UserRole.REVIEWER)
    with pytest.raises(AuthorizationError, match="Four-eyes"):
        await review_uc.submit_review(
            self_reviewer,
            ReviewDecisionInput(
                expense_case_id=snap.case.expense_case_id,
                submission_version_id=ver_id,
                decision_type=DecisionType.APPROVE,
            ),
        )

    # Junior reviewer with 50,000 VND cap blocked from approving 110,000 VND invoice
    low_limit_rev = AuthenticatedActor(
        user_id=generate_uuid7(), role=UserRole.REVIEWER, approval_limit_vnd=Decimal("50000")
    )
    with pytest.raises(AuthorizationError, match="exceeds reviewer approval limit"):
        await review_uc.submit_review(
            low_limit_rev,
            ReviewDecisionInput(
                expense_case_id=snap.case.expense_case_id,
                submission_version_id=ver_id,
                decision_type=DecisionType.APPROVE,
            ),
        )

    # Senior reviewer rejects permanently with reason
    senior_rev = AuthenticatedActor(user_id=generate_uuid7(), role=UserRole.REVIEWER)
    rejected = await review_uc.submit_review(
        senior_rev,
        ReviewDecisionInput(
            expense_case_id=snap.case.expense_case_id,
            submission_version_id=ver_id,
            decision_type=DecisionType.REJECT,
            change_request_message="Chi phí cá nhân không thuộc diện hoàn ứng",
        ),
    )
    assert rejected.case.processing_status == CaseProcessingStatus.REJECTED
