"""Unit tests for CER/Exact Match evaluation, DataOps auditor, MLOps gate, AIOps SRE."""

import pytest

from receiptflow.domain.data_quality_auditor import DataOpsBounds, DataQualityAuditor
from receiptflow.domain.evaluation_metrics import EvalSampleOutcome, ReceiptEvaluationScorer
from receiptflow.domain.exceptions import DataOpsAuditError, DatasetPolicyViolationError
from receiptflow.domain.incident_diagnostician import IncidentDiagnostician, SloPolicy
from receiptflow.domain.mlops_gate import MlOpsGateThresholds, MlOpsPromotionGate
from receiptflow.domain.telemetry_aggregator import TelemetryAggregator
from receiptflow.domain.value_objects import ManifestFieldGroundTruth, ManifestRecord


def _build_manifest_record(
    doc_id: str,
    split: str,
    group_id: str,
    *,
    allow_external_api: bool = True,
) -> ManifestRecord:
    field = ManifestFieldGroundTruth(
        document_value="185.000đ",
        normalized_value="185000",
        present=True,
        readable=True,
    )
    return ManifestRecord(
        document_id=doc_id,
        dataset_source="mc_ocr",
        split=split,
        group_id=group_id,
        image_rel_path=f"samples/{doc_id}.jpg",
        sha256="a" * 64,
        allow_external_api=allow_external_api,
        allow_demo_display=True,
        seller=field,
        seller_address=field,
        timestamp=field,
        total_cost_amount=185000,
        total_cost_present=True,
        total_cost_readable=True,
        currency="VND",
    )


def test_cer_and_exact_match_scorer_handles_abstention_and_tail_latency() -> None:
    assert ReceiptEvaluationScorer.compute_cer("nhà sách minh an", "nhà sách minh an") == 0.0
    cer = ReceiptEvaluationScorer.compute_cer("nhà sách minh an", "nhà sách minh ân")
    assert 0.0 < cer < 0.15

    outcomes = [
        EvalSampleOutcome(
            case_id="1",
            succeeded=True,
            seller_cer=0.0,
            seller_exact=True,
            timestamp_exact=True,
            total_cost_exact=True,
            latency_ms=1800.0,
            cost_usd=0.0004,
        ),
        EvalSampleOutcome(
            case_id="2",
            succeeded=True,
            seller_cer=0.05,
            seller_exact=False,
            timestamp_exact=True,
            total_cost_exact=True,
            latency_ms=3200.0,
            cost_usd=0.0005,
        ),
    ]
    report = ReceiptEvaluationScorer.aggregate(outcomes)
    assert report["total_cost_exact_match"] == 1.0
    assert report["document_exact_match"] == 0.5
    assert report["extraction_p95_ms"] >= 1800.0


def test_dataops_auditor_blocks_group_leakage_and_external_api_violation() -> None:
    auditor = DataQualityAuditor(DataOpsBounds(min_manifest_records=2))
    leaked_records = [
        _build_manifest_record("doc1", "dev", "same_store"),
        _build_manifest_record("doc2", "test", "same_store"),
    ]
    with pytest.raises(DataOpsAuditError, match="Group split leakage"):
        auditor.enforce(leaked_records)

    restricted = [
        _build_manifest_record("doc1", "dev", "store_a", allow_external_api=False),
        _build_manifest_record("doc2", "val", "store_b", allow_external_api=True),
    ]
    auditor.enforce(restricted)
    with pytest.raises(DatasetPolicyViolationError):
        auditor.enforce_external_api_gate(restricted)


def test_mlops_promotion_gate_evaluates_thresholds_and_bootstrap_ci() -> None:
    gate = MlOpsPromotionGate(MlOpsGateThresholds(min_total_cost_exact_match=0.90))
    metrics = {
        "seller_cer": 0.04,
        "seller_exact_match": 0.92,
        "timestamp_exact_match": 0.95,
        "total_cost_exact_match": 0.96,
        "document_exact_match": 0.88,
        "failure_ratio": 0.0,
        "extraction_p95_ms": 2600.0,
    }
    decision = gate.evaluate(
        stage_metrics=metrics,
        total_cost_binary_scores=[1.0] * 24 + [0.0],
        manifest_sha256="b" * 64,
        config_sha256="c" * 64,
    )
    assert decision.decision == "PROMOTE"
    assert decision.total_cost_ci_95[0] >= 0.80


def test_aiops_telemetry_and_sre_diagnostician_detect_drift_and_outage() -> None:
    policy = SloPolicy(minimum_events_for_alert=4, max_human_correction_drift_ratio=0.25)
    telemetry = TelemetryAggregator(long_window_seconds=3600, short_window_seconds=300)
    diagnostician = IncidentDiagnostician(policy)

    for _ in range(5):
        telemetry.record_extraction(
            succeeded=True,
            ocr_ms=500.0,
            llm_ms=700.0,
            total_ms=1300.0,
            had_ambiguous_amount=False,
        )
        telemetry.record_review(human_edited=True)

    snapshot = telemetry.snapshot(latency_threshold_ms=policy.latency_threshold_ms)
    diagnosis = diagnostician.diagnose(snapshot)
    assert diagnosis.severity == "TICKET"
    assert diagnosis.fault_domain == "HUMAN_CORRECTION_DRIFT"
    prom_text = telemetry.render_prometheus(policy)
    assert "receiptflow_extractions_total" in prom_text
