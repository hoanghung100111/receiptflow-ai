"""Operational workflows executing DataOps audits, MLOps gates, SROIE import, benchmarks."""

import hashlib
import json
from dataclasses import asdict
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal

from receiptflow.adapters.outbound.ai_cloud.cloud_llm_vlm_adapters import (
    CloudStructuredLlmAdapter,
)
from receiptflow.adapters.outbound.storage.huggingface_sroie_importer import (
    HuggingFaceSroieImporterAdapter,
)
from receiptflow.adapters.outbound.storage.jsonl_manifest_loader import (
    JsonlDatasetManifestAdapter,
)
from receiptflow.application.run_benchmark import RunBenchmarkUseCase
from receiptflow.bootstrap import build_lexicon, build_pipeline_adapter
from receiptflow.config.settings import AppSettings
from receiptflow.domain.data_quality_auditor import DataOpsBounds, DataQualityAuditor
from receiptflow.domain.evaluation_metrics import EvalSampleOutcome, ReceiptEvaluationScorer
from receiptflow.domain.mlops_gate import MlOpsGateThresholds, MlOpsPromotionGate
from receiptflow.domain.normalization import ReceiptFieldNormalizer
from receiptflow.domain.spatial_layout import SpatialLayoutBuilder
from receiptflow.domain.verification import ReceiptVerificationService

BenchmarkPipelineChoice = Literal[
    "A_paddle_vl_llm", "B_direct_vlm", "C_unlimited_ocr_llm", "D_oracle_ocr_llm"
]


def run_dataops_audit(
    settings: AppSettings, manifest_override: Path | None = None
) -> dict[str, Any]:
    """Audit dataset manifest integrity, split disjointness, external API flags."""
    loader = JsonlDatasetManifestAdapter(
        manifest_path=manifest_override or settings.paths.manifest_path,
        dataset_root=settings.root_dir / "data",
    )
    records, digest = loader.load_manifest()
    auditor = DataQualityAuditor(DataOpsBounds(**settings.ops.dataops.model_dump()))
    report = auditor.enforce(records)
    result = asdict(report)
    result["manifest_sha256"] = digest
    return result


def run_sroie_import(
    settings: AppSettings,
    *,
    train_limit: int = 120,
    test_limit: int = 40,
    output_manifest_path: Path | None = None,
) -> dict[str, Any]:
    """Download jsdnrs/ICDAR2019-SROIE samples over HTTPS into governed manifest."""
    normalizer = ReceiptFieldNormalizer(build_lexicon(settings), default_currency="MYR")
    importer = HuggingFaceSroieImporterAdapter(
        dataset_root=settings.root_dir / "data",
        normalizer=normalizer,
    )
    dest = output_manifest_path or (
        settings.root_dir / "data" / "manifests" / "sroie_manifest.jsonl"
    )
    summary = importer.import_to_manifest(
        output_manifest_path=dest,
        train_limit=train_limit,
        test_limit=test_limit,
    )
    audit = run_dataops_audit(settings, manifest_override=dest)
    summary["dataops_audit"] = audit
    return summary


def run_golden_mlops_gate(settings: AppSettings) -> dict[str, Any]:
    """Evaluate multi-currency golden slice enforcing MLOps promotion gate."""
    audit_report = run_dataops_audit(settings)
    raw_bytes = settings.paths.golden_eval_path.read_bytes()
    golden_digest = hashlib.sha256(raw_bytes).hexdigest()
    cases = json.loads(raw_bytes.decode("utf-8"))

    lexicon = build_lexicon(settings)
    normalizer = ReceiptFieldNormalizer(
        lexicon, default_currency=settings.pipelines.default_currency
    )
    verifier = ReceiptVerificationService(
        lexicon, normalizer, min_sharpness_score=settings.storage.min_sharpness_score
    )

    outcomes: list[EvalSampleOutcome] = []
    binary_cost_scores: list[float] = []

    for item in cases:
        pred = dict(item["predicted"])
        gt = dict(item["ground_truth"])
        lines = [str(row) for row in item["spatial_ocr_lines"]]

        pred_seller = normalizer.normalize_seller_for_eval(pred.get("seller"))
        pred_ts = normalizer.normalize_timestamp(pred.get("timestamp"))
        pred_amt = normalizer.normalize_amount(pred.get("total_cost_raw")).amount

        verifier.verify(
            seller_normalized=pred_seller,
            timestamp_normalized=pred_ts,
            total_cost_normalized=pred_amt,
            spatial_lines_text=lines,
            sharpness_score=80.0,
            is_duplicate_image=False,
        )

        raw_gt_cost = gt.get("total_cost")
        gt_cost = Decimal(str(raw_gt_cost)) if raw_gt_cost is not None else None
        seller_cer = ReceiptEvaluationScorer.compute_cer(pred_seller, gt.get("seller"))
        seller_exact = ReceiptEvaluationScorer.score_nullable_exact(pred_seller, gt.get("seller"))
        ts_exact = ReceiptEvaluationScorer.score_timestamp_exact(pred_ts, gt.get("timestamp"))
        cost_exact = ReceiptEvaluationScorer.score_nullable_exact(pred_amt, gt_cost)

        outcomes.append(
            EvalSampleOutcome(
                case_id=str(item["case_id"]),
                succeeded=True,
                seller_cer=seller_cer,
                seller_exact=seller_exact,
                timestamp_exact=ts_exact,
                total_cost_exact=cost_exact,
                latency_ms=float(
                    item.get(
                        "simulated_latency_ms",
                        settings.ops.mlops_gate.default_simulated_latency_ms,
                    )
                ),
                cost_usd=settings.ops.mlops_gate.default_simulated_cost_usd,
            )
        )
        binary_cost_scores.append(1.0 if cost_exact else 0.0)

    summary = ReceiptEvaluationScorer.aggregate(outcomes)
    gate = MlOpsPromotionGate(
        MlOpsGateThresholds(
            **settings.ops.mlops_gate.model_dump(
                exclude={"default_simulated_latency_ms", "default_simulated_cost_usd"}
            )
        )
    )
    verdict = gate.enforce(
        stage_metrics=summary,
        total_cost_binary_scores=binary_cost_scores,
        manifest_sha256=golden_digest,
        config_sha256=settings.config_sha256,
    )
    output = asdict(verdict)
    output["dataops_records_verified"] = audit_report["total_records"]
    return output


def run_live_benchmark(
    settings: AppSettings,
    *,
    pipeline_code: BenchmarkPipelineChoice,
    split: str = "val",
    unlock_final_test: bool = False,
    manifest_override: Path | None = None,
) -> dict[str, Any]:
    """Run Cloud AI pipeline A/B/C or Oracle OCR ablation D against dataset split."""
    loader = JsonlDatasetManifestAdapter(
        manifest_path=manifest_override or settings.paths.manifest_path,
        dataset_root=settings.root_dir / "data",
    )
    auditor = DataQualityAuditor(DataOpsBounds(**settings.ops.dataops.model_dump()))
    normalizer = ReceiptFieldNormalizer(
        build_lexicon(settings), default_currency=settings.pipelines.default_currency
    )
    use_case = RunBenchmarkUseCase(
        manifest_port=loader,
        auditor=auditor,
        normalizer=normalizer,
    )

    if pipeline_code == "D_oracle_ocr_llm":
        extractor = CloudStructuredLlmAdapter(
            **settings.pipelines.llm_extractor.model_dump(exclude={"max_pixels"})
        )
        layout = SpatialLayoutBuilder(
            y_tolerance_ratio=settings.pipelines.spatial_y_tolerance_ratio
        )
        return use_case.evaluate_oracle_ocr_ablation(
            extractor=extractor,
            layout_builder=layout,
            prompt_template=settings.prompts["extract_spatial_ocr"],
            split=split,
            unlock_final_test=unlock_final_test,
        )

    pipeline = build_pipeline_adapter(settings, pipeline_code=pipeline_code)
    return use_case.evaluate_pipeline(
        pipeline,
        split=split,
        unlock_final_test=unlock_final_test,
    )


def run_email_ingestion(
    settings: AppSettings,
    *,
    host: str,
    username: str,
    password: str,
    port: int = 993,
    mailbox: str = "INBOX",
    limit: int = 20,
) -> dict[str, object]:
    """Poll AP IMAP inbox submitting unread invoice attachments as ExpenseCases."""
    import asyncio

    from receiptflow.adapters.outbound.ingestion.imap_email_inbox import ImapEmailInboxAdapter
    from receiptflow.application.ingest_email_invoices import IngestEmailInvoicesUseCase
    from receiptflow.bootstrap import build_application_container

    container = build_application_container(settings, role="worker")
    inbox = ImapEmailInboxAdapter(
        host=host, username=username, password=password, port=port, mailbox=mailbox
    )
    uc = IngestEmailInvoicesUseCase(inbox=inbox, submission_port=container.submit_uc)

    async def _execute() -> dict[str, object]:
        from dataclasses import asdict

        await container.persistence.initialize()
        try:
            return asdict(await uc.ingest_batch(limit=limit))
        finally:
            await container.persistence.close()

    return asyncio.run(_execute())
