"""Unit tests covering failure branches, rate limiting, MLOps gate blocks, SRE PAGE alerts."""

import asyncio

import pytest
from tests.fakes import (
    FakeAutomationWebhookAdapter,
    FakeDatasetManifestAdapter,
    FakeExtractionPipelineAdapter,
    InMemoryReceiptStorageAdapter,
)

from receiptflow.adapters.outbound.observability.otel_prometheus_telemetry import (
    OtelPrometheusTelemetryAdapter,
)
from receiptflow.adapters.outbound.persistence.async_memory_repository import (
    AsyncInMemoryPersistenceAdapter,
)
from receiptflow.adapters.security.sliding_window_rate_limiter import (
    SlidingWindowRateLimiterAdapter,
)
from receiptflow.application.async_dispatch_outbox import AsyncSyncWorkflowUseCase
from receiptflow.application.async_review_receipt import AsyncReviewReceiptUseCase
from receiptflow.application.async_submit_receipt import AsyncSubmitReceiptUseCase
from receiptflow.application.run_benchmark import RunBenchmarkUseCase
from receiptflow.domain.data_quality_auditor import DataOpsBounds, DataQualityAuditor
from receiptflow.domain.entities import OutboxEvent
from receiptflow.domain.enums import DecisionType, OutboxEventType, OutboxStatus, UserRole
from receiptflow.domain.exceptions import (
    ConflictDomainError,
    MlOpsGateError,
    RateLimitExceededError,
    ResourceNotFoundError,
    ValidationDomainError,
)
from receiptflow.domain.incident_diagnostician import IncidentDiagnostician, SloPolicy
from receiptflow.domain.mlops_gate import MlOpsGateThresholds, MlOpsPromotionGate
from receiptflow.domain.normalization import ReceiptFieldNormalizer
from receiptflow.domain.telemetry_aggregator import TelemetryAggregator
from receiptflow.domain.value_objects import (
    AuthenticatedActor,
    ManifestFieldGroundTruth,
    ManifestRecord,
    NormalizationLexicon,
)
from receiptflow.ports.driving import ReviewDecisionInput


def _min_lexicon() -> NormalizationLexicon:
    return NormalizationLexicon(
        currency_aliases={"đ": "VND"},
        shorthand_thousand_suffixes=("k",),
        total_line_keywords=("tổng cộng",),
        subtotal_keywords=("tạm tính",),
        discount_keywords=("chiết khấu",),
        tax_keywords=("vat",),
        non_total_cash_keywords=("tiền khách đưa",),
        seller_prefix_stopwords=(),
    )


def test_mlops_gate_blocks_and_raises_when_metrics_breach_thresholds() -> None:
    gate = MlOpsPromotionGate(MlOpsGateThresholds())
    bad_metrics = {
        "seller_cer": 0.45,
        "seller_exact_match": 0.50,
        "timestamp_exact_match": 0.60,
        "total_cost_exact_match": 0.70,
        "document_exact_match": 0.40,
        "failure_ratio": 0.20,
        "extraction_p95_ms": 25000.0,
    }
    with pytest.raises(MlOpsGateError):
        gate.enforce(bad_metrics, [], "short", "short")


def test_diagnostician_localizes_ocr_page_llm_breach_and_sync_outage() -> None:
    policy = SloPolicy(minimum_events_for_alert=3)
    diag = IncidentDiagnostician(policy)

    tel_ocr = TelemetryAggregator()
    for _ in range(4):
        tel_ocr.record_extraction(
            succeeded=False, ocr_ms=9000.0, llm_ms=100.0, total_ms=9100.0, had_ambiguous_amount=True
        )
    res_ocr = diag.diagnose(tel_ocr.snapshot(latency_threshold_ms=8000.0))
    assert res_ocr.severity == "PAGE"
    assert res_ocr.fault_domain == "UPSTREAM_OCR_DEGRADATION"

    tel_llm = TelemetryAggregator()
    for _ in range(4):
        tel_llm.record_extraction(
            succeeded=False, ocr_ms=0.0, llm_ms=0.0, total_ms=0.0, had_ambiguous_amount=False
        )
    res_llm = diag.diagnose(tel_llm.snapshot(latency_threshold_ms=8000.0))
    assert res_llm.fault_domain == "UPSTREAM_LLM_AVAILABILITY_BREACH"

    tel_sync = TelemetryAggregator()
    for _ in range(4):
        tel_sync.record_sync(succeeded=False)
    res_sync = diag.diagnose(tel_sync.snapshot(latency_threshold_ms=8000.0))
    assert res_sync.fault_domain == "SHEETS_SYNC_OUTAGE"


def test_sliding_window_rate_limiter_enforces_quota() -> None:
    limiter = SlidingWindowRateLimiterAdapter(enabled=True, window_seconds=60)
    limiter.check_quota("u1", 2)
    limiter.check_quota("u1", 2)
    with pytest.raises(RateLimitExceededError):
        limiter.check_quota("u1", 2)


def test_use_case_negative_validation_conflict_and_outbox_retry_paths() -> None:
    async def _run() -> None:
        db = AsyncInMemoryPersistenceAdapter()
        await db.initialize()
        storage = InMemoryReceiptStorageAdapter()
        telemetry = OtelPrometheusTelemetryAdapter(aggregator=TelemetryAggregator())
        normalizer = ReceiptFieldNormalizer(_min_lexicon())
        submit_uc = AsyncSubmitReceiptUseCase(repo=db, storage=storage, telemetry=telemetry)
        review_uc = AsyncReviewReceiptUseCase(repo=db, normalizer=normalizer, telemetry=telemetry)
        sub = AuthenticatedActor("u1", UserRole.SUBMITTER)
        rev = AuthenticatedActor("r1", UserRole.REVIEWER)

        with pytest.raises(ValidationDomainError):
            await submit_uc.submit_new_case(
                actor=sub,
                image_bytes=b"img",
                mime_type="image/jpeg",
                purpose="   ",
                description="",
            )

        with pytest.raises(ResourceNotFoundError):
            await submit_uc.resubmit_version(
                actor=sub, expense_case_id="missing", image_bytes=b"img", mime_type="image/jpeg"
            )

        snap = await submit_uc.submit_new_case(
            actor=sub,
            image_bytes=b"img",
            mime_type="image/jpeg",
            purpose="Ăn trưa",
            description="",
        )
        cid = snap.case.expense_case_id
        vid = snap.versions[0].submission_version_id
        db.cases[cid] = db.cases[cid].mark_ready_for_review("2026-11-30T10:00:05Z")

        with pytest.raises(ConflictDomainError):
            await review_uc.submit_review(
                actor=rev,
                payload=ReviewDecisionInput(
                    expense_case_id=cid,
                    submission_version_id="stale-version",
                    decision_type=DecisionType.APPROVE,
                ),
            )

        with pytest.raises(ValidationDomainError):
            await review_uc.submit_review(
                actor=rev,
                payload=ReviewDecisionInput(
                    expense_case_id=cid,
                    submission_version_id=vid,
                    decision_type=DecisionType.REQUEST_CHANGES,
                    change_request_message="   ",
                ),
            )

        with pytest.raises(ValidationDomainError):
            await review_uc.submit_review(
                actor=rev,
                payload=ReviewDecisionInput(
                    expense_case_id=cid,
                    submission_version_id=vid,
                    decision_type=DecisionType.APPROVE,
                ),
            )

        failing_webhook = FakeAutomationWebhookAdapter(should_fail=True)
        sync_uc = AsyncSyncWorkflowUseCase(
            repo=db, outbox=db, sink=failing_webhook, telemetry=telemetry
        )
        db.outbox["ev-fail"] = OutboxEvent(
            outbox_event_id="ev-fail",
            event_type=OutboxEventType.CASE_APPROVED_FOR_SYNC,
            expense_case_id=cid,
            submission_version_id=vid,
            idempotency_key="k1",
            payload={},
            event_status=OutboxStatus.PENDING,
            attempt_count=0,
            max_attempts=3,
            available_at="2026-11-30T00:00:00Z",
            locked_until=None,
            last_error=None,
            created_at="2026-11-30T00:00:00Z",
            dispatched_at=None,
        )
        assert await sync_uc.dispatch_pending_outbox("wrk-out", limit=5) == 0

    asyncio.run(_run())

    field = ManifestFieldGroundTruth("SHOP", "shop", True, True)
    rec = ManifestRecord(
        document_id="d1",
        dataset_source="mc_ocr",
        split="val",
        group_id="g1",
        image_rel_path="x.jpg",
        sha256="a" * 64,
        allow_external_api=True,
        allow_demo_display=True,
        seller=field,
        seller_address=field,
        timestamp=field,
        total_cost_amount=10000,
        total_cost_present=True,
        total_cost_readable=True,
        currency="VND",
    )
    bench = RunBenchmarkUseCase(
        manifest_port=FakeDatasetManifestAdapter([rec]),
        auditor=DataQualityAuditor(DataOpsBounds(min_manifest_records=1)),
        normalizer=ReceiptFieldNormalizer(_min_lexicon()),
    )
    failed_eval = bench.evaluate_pipeline(FakeExtractionPipelineAdapter(fail_times=2), split="val")
    assert failed_eval["metrics"]["failure_ratio"] == 1.0
