"""Benchmark evaluation use case with async concurrency, JSONL checkpoints, 4-field scoring."""

import asyncio
import json
import time
from dataclasses import asdict
from pathlib import Path
from typing import Any

from receiptflow.domain.data_quality_auditor import DataQualityAuditor
from receiptflow.domain.evaluation_metrics import EvalSampleOutcome, ReceiptEvaluationScorer
from receiptflow.domain.exceptions import ReceiptFlowError, ValidationDomainError
from receiptflow.domain.normalization import ReceiptFieldNormalizer
from receiptflow.domain.spatial_layout import SpatialLayoutBuilder
from receiptflow.domain.value_objects import ManifestRecord, RawStructuredExtraction
from receiptflow.ports.ai_extraction import ExtractionPipelinePort, StructuredExtractorPort
from receiptflow.ports.storage import DatasetManifestPort


class RunBenchmarkUseCase:
    """Enforces DataOps split locks plus external API license gates during evaluation."""

    def __init__(
        self,
        *,
        manifest_port: DatasetManifestPort,
        auditor: DataQualityAuditor,
        normalizer: ReceiptFieldNormalizer,
    ) -> None:
        self._manifest_port = manifest_port
        self._auditor = auditor
        self._normalizer = normalizer

    def evaluate_pipeline(
        self,
        pipeline: ExtractionPipelinePort,
        *,
        split: str = "val",
        unlock_final_test: bool = False,
        checkpoint_path: Path | None = None,
    ) -> dict[str, Any]:
        """Run end-to-end pipeline over target split returning 4-field accuracy, latency, cost."""
        return asyncio.run(
            self.evaluate_pipeline_async(
                pipeline,
                split=split,
                unlock_final_test=unlock_final_test,
                concurrency=1,
                checkpoint_path=checkpoint_path,
            )
        )

    async def evaluate_pipeline_async(
        self,
        pipeline: ExtractionPipelinePort,
        *,
        split: str = "val",
        unlock_final_test: bool = False,
        concurrency: int = 8,
        checkpoint_path: Path | None = None,
    ) -> dict[str, Any]:
        """Concurrently evaluate pipeline with JSONL checkpoint resume plus true failure latency."""
        selected, manifest_sha256 = self._select_governed_split(
            split=split, unlock_final_test=unlock_final_test
        )
        cached = self._load_checkpoint(checkpoint_path) if checkpoint_path else {}
        sem = asyncio.Semaphore(max(1, concurrency))
        lock = asyncio.Lock()

        async def _eval_one(rec: ManifestRecord) -> EvalSampleOutcome:
            if rec.document_id in cached:
                return cached[rec.document_id]
            async with sem:
                img_bytes, mime_type = await asyncio.to_thread(
                    self._manifest_port.read_sample_image, rec
                )
                t0 = time.perf_counter()
                try:
                    out = await asyncio.to_thread(pipeline.execute, img_bytes, mime_type)
                    outcome = self._score_prediction(
                        rec=rec,
                        raw=out.raw_extraction,
                        latency_ms=out.total_latency_ms,
                        cost_usd=out.estimated_cost_usd,
                    )
                except ReceiptFlowError:
                    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                    outcome = self._failed_outcome(rec.document_id, elapsed_ms)

                if checkpoint_path is not None:
                    async with lock:
                        self._append_checkpoint(checkpoint_path, outcome)
                return outcome

        outcomes = list(await asyncio.gather(*(_eval_one(r) for r in selected)))
        total_cost_binary = [1.0 if o.total_cost_exact else 0.0 for o in outcomes]
        return {
            "pipeline_code": pipeline.pipeline_code,
            "split": split,
            "manifest_sha256": manifest_sha256,
            "metrics": ReceiptEvaluationScorer.aggregate(outcomes),
            "total_cost_binary_scores": total_cost_binary,
        }

    def evaluate_oracle_ocr_ablation(
        self,
        *,
        extractor: StructuredExtractorPort,
        layout_builder: SpatialLayoutBuilder,
        prompt_template: str,
        split: str = "val",
        unlock_final_test: bool = False,
    ) -> dict[str, Any]:
        """Isolate pure LLM extraction accuracy using ground-truth OCR boxes (Pipeline D)."""
        selected, manifest_sha256 = self._select_governed_split(
            split=split, unlock_final_test=unlock_final_test
        )
        outcomes: list[EvalSampleOutcome] = []
        total_cost_binary: list[float] = []

        for rec in selected:
            if not rec.oracle_ocr_lines:
                raise ValidationDomainError(
                    f"Document '{rec.document_id}' lacks oracle_ocr_lines for Pipeline D ablation"
                )
            _, spatial_text = layout_builder.build_lines(rec.oracle_ocr_lines)
            t0 = time.perf_counter()
            try:
                raw_ext, llm_ms, cost_usd = extractor.extract_from_spatial_text(
                    spatial_text, prompt_template
                )
            except ReceiptFlowError:
                elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                outcomes.append(self._failed_outcome(rec.document_id, elapsed_ms))
                total_cost_binary.append(0.0)
                continue

            outcome = self._score_prediction(
                rec=rec, raw=raw_ext, latency_ms=llm_ms, cost_usd=cost_usd
            )
            outcomes.append(outcome)
            total_cost_binary.append(1.0 if outcome.total_cost_exact else 0.0)

        return {
            "pipeline_code": "D_oracle_ocr_llm",
            "split": split,
            "manifest_sha256": manifest_sha256,
            "metrics": ReceiptEvaluationScorer.aggregate(outcomes),
            "total_cost_binary_scores": total_cost_binary,
        }

    def _select_governed_split(
        self, *, split: str, unlock_final_test: bool
    ) -> tuple[list[ManifestRecord], str]:
        if split == "test" and not unlock_final_test:
            raise ValidationDomainError(
                "Split 'test' is locked during development; pass unlock_final_test=True for report"
            )
        all_records, manifest_sha256 = self._manifest_port.load_manifest()
        self._auditor.enforce(all_records)
        selected = [rec for rec in all_records if rec.split == split]
        if not selected:
            raise ValidationDomainError(f"No manifest records found for split '{split}'")
        self._auditor.enforce_external_api_gate(selected)
        return selected, manifest_sha256

    def _score_prediction(
        self,
        *,
        rec: ManifestRecord,
        raw: RawStructuredExtraction,
        latency_ms: float,
        cost_usd: float,
    ) -> EvalSampleOutcome:
        pred_seller = self._normalizer.normalize_seller_for_eval(raw.seller_raw)
        pred_addr = self._normalizer.normalize_seller_for_eval(raw.seller_address_raw)
        pred_ts = self._normalizer.normalize_timestamp(raw.timestamp_raw)
        pred_amt = self._normalizer.normalize_amount(raw.total_cost_raw).amount

        gt_seller = (
            rec.seller.normalized_value if (rec.seller.present and rec.seller.readable) else None
        )
        gt_addr = (
            rec.seller_address.normalized_value
            if (rec.seller_address.present and rec.seller_address.readable)
            else None
        )
        gt_ts = (
            rec.timestamp.normalized_value
            if (rec.timestamp.present and rec.timestamp.readable)
            else None
        )
        gt_cost = (
            rec.total_cost_amount if (rec.total_cost_present and rec.total_cost_readable) else None
        )

        return EvalSampleOutcome(
            case_id=rec.document_id,
            succeeded=True,
            seller_cer=ReceiptEvaluationScorer.compute_cer(pred_seller, gt_seller),
            seller_exact=ReceiptEvaluationScorer.score_nullable_exact(pred_seller, gt_seller),
            timestamp_exact=ReceiptEvaluationScorer.score_timestamp_exact(pred_ts, gt_ts),
            total_cost_exact=ReceiptEvaluationScorer.score_nullable_exact(pred_amt, gt_cost),
            latency_ms=latency_ms,
            cost_usd=cost_usd,
            seller_address_cer=ReceiptEvaluationScorer.compute_cer(pred_addr, gt_addr),
            seller_address_exact=ReceiptEvaluationScorer.score_nullable_exact(pred_addr, gt_addr),
        )

    @staticmethod
    def _failed_outcome(case_id: str, elapsed_ms: float) -> EvalSampleOutcome:
        return EvalSampleOutcome(
            case_id=case_id,
            succeeded=False,
            seller_cer=1.0,
            seller_exact=False,
            timestamp_exact=False,
            total_cost_exact=False,
            latency_ms=max(0.01, elapsed_ms),
            cost_usd=0.0,
            seller_address_cer=1.0,
            seller_address_exact=False,
        )

    @staticmethod
    def _load_checkpoint(path: Path) -> dict[str, EvalSampleOutcome]:
        if not path.is_file():
            return {}
        loaded: dict[str, EvalSampleOutcome] = {}
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            item = json.loads(line)
            loaded[str(item["case_id"])] = EvalSampleOutcome(**item)
        return loaded

    @staticmethod
    def _append_checkpoint(path: Path, outcome: EvalSampleOutcome) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(asdict(outcome), ensure_ascii=False) + "\n")
