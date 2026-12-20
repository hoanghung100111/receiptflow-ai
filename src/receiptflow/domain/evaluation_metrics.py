"""Evaluation metrics calculator computing four-field CER, exact match, tail latency."""

import math
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass


@dataclass(frozen=True)
class EvalSampleOutcome:
    """Per-document benchmark evaluation measurements across four canonical fields."""

    case_id: str
    succeeded: bool
    seller_cer: float
    seller_exact: bool
    timestamp_exact: bool
    total_cost_exact: bool
    latency_ms: float
    cost_usd: float
    seller_address_cer: float = 0.0
    seller_address_exact: bool = True


class ReceiptEvaluationScorer:
    """Computes character error rate plus field/document exact-match aggregates."""

    @staticmethod
    def compute_cer(predicted: str | None, reference: str | None) -> float:
        """Calculate NFC-normalized Levenshtein Character Error Rate in [0.0, 1.0]."""
        pred_norm = unicodedata.normalize("NFC", predicted or "").strip().casefold()
        ref_norm = unicodedata.normalize("NFC", reference or "").strip().casefold()
        if not ref_norm:
            return 0.0 if not pred_norm else 1.0
        distance = ReceiptEvaluationScorer._levenshtein(pred_norm, ref_norm)
        return min(1.0, distance / len(ref_norm))

    @staticmethod
    def score_nullable_exact(predicted: object, reference: object) -> bool:
        """Compare predicted value against ground truth supporting null abstention."""
        if reference is None:
            return predicted is None
        return predicted == reference

    @staticmethod
    def score_timestamp_exact(predicted_iso: str | None, reference_iso: str | None) -> bool:
        """Check date or timestamp equivalence after ISO-8601 normalization."""
        if reference_iso is None:
            return predicted_iso is None
        if predicted_iso is None:
            return False
        if len(reference_iso) == 10 or len(predicted_iso) == 10:
            return predicted_iso[:10] == reference_iso[:10]
        return predicted_iso == reference_iso

    @staticmethod
    def aggregate(outcomes: Sequence[EvalSampleOutcome]) -> dict[str, float]:
        """Aggregate sample outcomes into four-field accuracy, clean latency, cost metrics."""
        total = len(outcomes)
        if total == 0:
            return {
                "sample_count": 0.0,
                "seller_cer": 1.0,
                "seller_exact_match": 0.0,
                "seller_address_cer": 1.0,
                "seller_address_exact_match": 0.0,
                "timestamp_exact_match": 0.0,
                "total_cost_exact_match": 0.0,
                "document_exact_match": 0.0,
                "document_exact_match_4f": 0.0,
                "failure_ratio": 1.0,
                "extraction_p50_ms": 0.0,
                "extraction_p95_ms": 0.0,
                "avg_cost_usd": 0.0,
            }

        failures = sum(1 for item in outcomes if not item.succeeded)
        seller_cer = sum(item.seller_cer for item in outcomes) / total
        seller_em = sum(1 for item in outcomes if item.seller_exact) / total
        addr_cer = sum(item.seller_address_cer for item in outcomes) / total
        addr_em = sum(1 for item in outcomes if item.seller_address_exact) / total
        ts_em = sum(1 for item in outcomes if item.timestamp_exact) / total
        cost_em = sum(1 for item in outcomes if item.total_cost_exact) / total

        doc_core3_em = (
            sum(
                1
                for item in outcomes
                if item.succeeded
                and item.seller_exact
                and item.timestamp_exact
                and item.total_cost_exact
            )
            / total
        )
        doc_4f_em = (
            sum(
                1
                for item in outcomes
                if item.succeeded
                and item.seller_exact
                and item.seller_address_exact
                and item.timestamp_exact
                and item.total_cost_exact
            )
            / total
        )
        measured_latencies = sorted(item.latency_ms for item in outcomes if item.latency_ms > 0.0)
        if not measured_latencies:
            measured_latencies = [0.0]
        avg_cost = sum(item.cost_usd for item in outcomes) / total

        return {
            "sample_count": float(total),
            "seller_cer": round(seller_cer, 4),
            "seller_exact_match": round(seller_em, 4),
            "seller_address_cer": round(addr_cer, 4),
            "seller_address_exact_match": round(addr_em, 4),
            "timestamp_exact_match": round(ts_em, 4),
            "total_cost_exact_match": round(cost_em, 4),
            "document_exact_match": round(doc_core3_em, 4),
            "document_exact_match_4f": round(doc_4f_em, 4),
            "failure_ratio": round(failures / total, 4),
            "extraction_p50_ms": round(
                ReceiptEvaluationScorer._percentile(measured_latencies, 0.50), 2
            ),
            "extraction_p95_ms": round(
                ReceiptEvaluationScorer._percentile(measured_latencies, 0.95), 2
            ),
            "avg_cost_usd": round(avg_cost, 6),
        }

    @staticmethod
    def _percentile(sorted_values: Sequence[float], quantile: float) -> float:
        if not sorted_values:
            return 0.0
        idx = max(0, min(len(sorted_values) - 1, math.ceil(quantile * len(sorted_values)) - 1))
        return float(sorted_values[idx])

    @staticmethod
    def _levenshtein(source: str, target: str) -> int:
        if source == target:
            return 0
        if not source:
            return len(target)
        if not target:
            return len(source)

        previous_row = list(range(len(target) + 1))
        for i, src_ch in enumerate(source, start=1):
            current_row = [i]
            for j, tgt_ch in enumerate(target, start=1):
                insert_cost = current_row[j - 1] + 1
                delete_cost = previous_row[j] + 1
                replace_cost = previous_row[j - 1] + (0 if src_ch == tgt_ch else 1)
                current_row.append(min(insert_cost, delete_cost, replace_cost))
            previous_row = current_row
        return previous_row[-1]
