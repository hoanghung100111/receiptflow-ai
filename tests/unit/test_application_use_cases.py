"""End-to-end unit tests for Application Use Cases using In-Memory Fake Adapters."""

import pytest
from tests.fakes import (
    FakeAutomationWebhookAdapter,
    FakeDatasetManifestAdapter,
    FakeExtractionPipelineAdapter,
    InMemoryPersistenceAdapter,
    InMemoryReceiptStorageAdapter,
)

from receiptflow.application.dispatch_outbox import SyncWorkflowUseCase
from receiptflow.application.process_extraction import ProcessExtractionUseCase
from receiptflow.application.review_receipt import ReviewCommand, ReviewReceiptUseCase
from receiptflow.application.run_benchmark import RunBenchmarkUseCase
from receiptflow.application.submit_receipt import SubmitReceiptUseCase
from receiptflow.domain.data_quality_auditor import DataOpsBounds, DataQualityAuditor
from receiptflow.domain.enums import (
    CaseProcessingStatus,
    DecisionType,
    OutboxEventType,
    RiskFlag,
    SyncStatus,
    UserRole,
)
from receiptflow.domain.exceptions import AuthorizationError, ValidationDomainError
from receiptflow.domain.normalization import ReceiptFieldNormalizer
from receiptflow.domain.telemetry_aggregator import TelemetryAggregator
from receiptflow.domain.value_objects import (
    AuthenticatedActor,
    ManifestFieldGroundTruth,
    ManifestRecord,
    NormalizationLexicon,
)
from receiptflow.domain.verification import ReceiptVerificationService


def _lexicon() -> NormalizationLexicon:
    return NormalizationLexicon(
        currency_aliases={"đ": "VND", "vnd": "VND"},
        shorthand_thousand_suffixes=("k",),
        total_line_keywords=("tổng thanh toán", "tổng cộng"),
        subtotal_keywords=("tạm tính",),
        discount_keywords=("chiết khấu",),
        tax_keywords=("vat",),
        non_total_cash_keywords=("tiền khách đưa", "tiền thừa"),
        seller_prefix_stopwords=(),
    )


def test_full_case_workflow_request_changes_resubmit_approve_and_idempotent_sync() -> None:
    db = InMemoryPersistenceAdapter()
    storage = InMemoryReceiptStorageAdapter()
    telemetry = TelemetryAggregator()
    lex = _lexicon()
    normalizer = ReceiptFieldNormalizer(lex)
    verifier = ReceiptVerificationService(lex, normalizer)

    submit_uc = SubmitReceiptUseCase(repo=db, storage=storage, max_job_attempts=3)
    extract_uc = ProcessExtractionUseCase(
        repo=db,
        queue=db,
        storage=storage,
        pipeline=FakeExtractionPipelineAdapter(),
        normalizer=normalizer,
        verifier=verifier,
        telemetry=telemetry,
        prompt_sha256="1" * 64,
        config_sha256="2" * 64,
        lease_seconds=60,
    )
    review_uc = ReviewReceiptUseCase(repo=db, telemetry=telemetry, max_outbox_attempts=5)
    webhook = FakeAutomationWebhookAdapter()
    sync_uc = SyncWorkflowUseCase(
        repo=db,
        outbox=db,
        webhook=webhook,
        telemetry=telemetry,
        lease_seconds=45,
    )

    submitter_an = AuthenticatedActor(user_id="user-an", role=UserRole.SUBMITTER)
    other_submitter = AuthenticatedActor(user_id="user-binh", role=UserRole.SUBMITTER)
    reviewer = AuthenticatedActor(user_id="user-rev", role=UserRole.REVIEWER)

    snap_v1 = submit_uc.submit_new_case(
        actor=submitter_an,
        image_bytes=b"receipt-image-v1",
        mime_type="image/jpeg",
        purpose="Mua vật tư cho nhóm",
        description="Giấy in phục vụ họp",
    )
    case_id = snap_v1.case.expense_case_id
    assert snap_v1.case.processing_status == CaseProcessingStatus.SUBMITTED
    assert snap_v1.versions[0].version_number == 1

    with pytest.raises(AuthorizationError):
        submit_uc.get_case_for_actor(other_submitter, case_id)

    assert extract_uc.process_next_job(worker_id="wrk-1") is True
    after_ext_v1 = submit_uc.get_case_for_actor(reviewer, case_id)
    assert after_ext_v1.case.processing_status == CaseProcessingStatus.READY_FOR_REVIEW
    run_v1 = after_ext_v1.extraction_runs[after_ext_v1.versions[0].submission_version_id]
    assert run_v1.total_cost_normalized == 185000
    assert run_v1.evidence_map["total_cost"][0]["line_id"] == "L04"

    with pytest.raises(AuthorizationError):
        review_uc.submit_review(
            actor=submitter_an,
            command=ReviewCommand(
                expense_case_id=case_id,
                submission_version_id=after_ext_v1.versions[0].submission_version_id,
                decision_type=DecisionType.APPROVE,
            ),
        )

    after_cr = review_uc.submit_review(
        actor=reviewer,
        command=ReviewCommand(
            expense_case_id=case_id,
            submission_version_id=after_ext_v1.versions[0].submission_version_id,
            decision_type=DecisionType.REQUEST_CHANGES,
            change_request_message="Ảnh hơi mờ góc ngày, vui lòng chụp lại rõ hơn.",
        ),
    )
    assert after_cr.case.processing_status == CaseProcessingStatus.CHANGES_REQUESTED
    assert sync_uc.dispatch_pending_outbox(limit=10) == 1
    assert webhook.dispatched[0].event_type == OutboxEventType.CHANGE_REQUEST_CONFIRMED

    snap_v2 = submit_uc.resubmit_version(
        actor=submitter_an,
        expense_case_id=case_id,
        image_bytes=b"receipt-image-v2-clear",
        mime_type="image/jpeg",
    )
    assert len(snap_v2.versions) == 2
    assert snap_v2.case.current_version_number == 2

    assert extract_uc.process_next_job(worker_id="wrk-1") is True
    ready_v2 = submit_uc.get_case_for_actor(reviewer, case_id)
    ver2_id = ready_v2.versions[1].submission_version_id

    approved = review_uc.submit_review(
        actor=reviewer,
        command=ReviewCommand(
            expense_case_id=case_id,
            submission_version_id=ver2_id,
            decision_type=DecisionType.APPROVE,
            seller="Nhà sách Minh An",
            seller_address="Cầu Giấy, Hà Nội",
            timestamp="2026-11-15T14:30:00",
            total_cost=190000,
            currency="VND",
        ),
    )
    assert approved.case.processing_status == CaseProcessingStatus.APPROVED
    assert approved.case.sync_status == SyncStatus.PENDING_SYNC
    assert "total_cost" in approved.review_decisions[ver2_id].edited_fields

    assert sync_uc.dispatch_pending_outbox(limit=10) == 1
    sync_event = webhook.dispatched[-1]
    assert sync_event.event_type == OutboxEventType.CASE_APPROVED_FOR_SYNC

    sync_uc.handle_n8n_sync_callback(
        expense_case_id=case_id,
        submission_version_id=ver2_id,
        idempotency_key=sync_event.idempotency_key,
        succeeded=False,
        external_row_ref=None,
        n8n_execution_id="exec-err-1",
        error_detail="Google Sheets 503",
    )
    failed_sync_snap = submit_uc.get_case_for_actor(reviewer, case_id)
    assert failed_sync_snap.case.processing_status == CaseProcessingStatus.APPROVED
    assert failed_sync_snap.case.sync_status == SyncStatus.SYNC_FAILED

    sync_uc.handle_n8n_sync_callback(
        expense_case_id=case_id,
        submission_version_id=ver2_id,
        idempotency_key=sync_event.idempotency_key,
        succeeded=True,
        external_row_ref="Sheet1!A12",
        n8n_execution_id="exec-ok-2",
        error_detail=None,
    )
    sync_uc.handle_n8n_sync_callback(
        expense_case_id=case_id,
        submission_version_id=ver2_id,
        idempotency_key=sync_event.idempotency_key,
        succeeded=True,
        external_row_ref="Sheet1!A12",
        n8n_execution_id="exec-ok-2",
        error_detail=None,
    )
    final_snap = submit_uc.get_case_for_actor(reviewer, case_id)
    assert final_snap.case.sync_status == SyncStatus.SYNCED
    assert len(final_snap.sync_records) == 1


def test_exhausted_cloud_api_retries_fallback_to_manual_review() -> None:
    db = InMemoryPersistenceAdapter()
    storage = InMemoryReceiptStorageAdapter()
    lex = _lexicon()
    normalizer = ReceiptFieldNormalizer(lex)
    verifier = ReceiptVerificationService(lex, normalizer)

    submit_uc = SubmitReceiptUseCase(repo=db, storage=storage, max_job_attempts=2)
    extract_uc = ProcessExtractionUseCase(
        repo=db,
        queue=db,
        storage=storage,
        pipeline=FakeExtractionPipelineAdapter(fail_times=5, retryable=True),
        normalizer=normalizer,
        verifier=verifier,
        telemetry=TelemetryAggregator(),
        prompt_sha256="1" * 64,
        config_sha256="2" * 64,
        lease_seconds=60,
        retry_backoff_seconds=0.0,
    )

    actor = AuthenticatedActor(user_id="u1", role=UserRole.SUBMITTER)
    snap = submit_uc.submit_new_case(
        actor=actor,
        image_bytes=b"img-bytes",
        mime_type="image/jpeg",
        purpose="Taxi",
        description="Đi gặp khách",
    )
    assert extract_uc.process_next_job(worker_id="wrk-1") is True
    assert extract_uc.process_next_job(worker_id="wrk-1") is True

    updated = submit_uc.get_case_for_actor(actor, snap.case.expense_case_id)
    assert updated.case.processing_status == CaseProcessingStatus.READY_FOR_REVIEW
    fallback_run = updated.extraction_runs[updated.versions[0].submission_version_id]
    assert RiskFlag.MANUAL_ENTRY_FALLBACK in fallback_run.risk_flags


def test_benchmark_use_case_locks_test_split_unless_explicitly_unlocked() -> None:
    field_seller = ManifestFieldGroundTruth("NHÀ SÁCH MINH AN", "nhà sách minh an", True, True)
    field_addr = ManifestFieldGroundTruth("Cầu Giấy, Hà Nội", "cầu giấy, hà nội", True, True)
    field_ts = ManifestFieldGroundTruth("15/11/2026 - 14:30", "2026-11-15T14:30:00", True, True)
    rec_val = ManifestRecord(
        document_id="val_1",
        dataset_source="mc_ocr",
        split="val",
        group_id="g1",
        image_rel_path="samples/val_1.jpg",
        sha256="a" * 64,
        allow_external_api=True,
        allow_demo_display=True,
        seller=field_seller,
        seller_address=field_addr,
        timestamp=field_ts,
        total_cost_amount=185000,
        total_cost_present=True,
        total_cost_readable=True,
        currency="VND",
    )
    rec_test = ManifestRecord(
        document_id="test_1",
        dataset_source="mc_ocr",
        split="test",
        group_id="g2",
        image_rel_path="samples/test_1.jpg",
        sha256="b" * 64,
        allow_external_api=True,
        allow_demo_display=False,
        seller=field_seller,
        seller_address=field_addr,
        timestamp=field_ts,
        total_cost_amount=185000,
        total_cost_present=True,
        total_cost_readable=True,
        currency="VND",
    )

    bench_uc = RunBenchmarkUseCase(
        manifest_port=FakeDatasetManifestAdapter([rec_val, rec_test]),
        auditor=DataQualityAuditor(DataOpsBounds(min_manifest_records=2)),
        normalizer=ReceiptFieldNormalizer(_lexicon()),
    )

    with pytest.raises(ValidationDomainError, match="unlock_final_test"):
        bench_uc.evaluate_pipeline(
            FakeExtractionPipelineAdapter(), split="test", unlock_final_test=False
        )

    val_result = bench_uc.evaluate_pipeline(FakeExtractionPipelineAdapter(), split="val")
    assert val_result["metrics"]["total_cost_exact_match"] == 1.0
