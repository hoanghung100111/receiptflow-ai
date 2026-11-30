"""Pure domain MLOps promotion gate evaluating receipt accuracy with bootstrap CI."""

import math
import random
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from receiptflow.domain.exceptions import MlOpsGateError


@dataclass(frozen=True)
class MlOpsGateThresholds:
    """Multi-metric promotion thresholds across CER, exact match, tail latency."""

    max_seller_cer: float = 0.18
    min_seller_exact_match: float = 0.80
    min_timestamp_exact_match: float = 0.85
    min_total_cost_exact_match: float = 0.90
    min_document_exact_match: float = 0.75
    max_failure_ratio: float = 0.05
    max_extraction_p95_ms: float = 15000.0
    bootstrap_resamples: int = 200
    random_seed: int = 42


@dataclass(frozen=True)
class MlOpsPromotionDecision:
    """Auditable promotion verdict backed by Google ML Test Score readiness pillars."""

    decision: str
    manifest_sha256: str
    config_sha256: str
    metrics: dict[str, float]
    total_cost_ci_95: tuple[float, float]
    ml_test_score_pillars: dict[str, bool]
    failed_checks: tuple[str, ...]


class MlOpsPromotionGate:
    """Evaluates candidate extraction runs before environment promotion."""

    def __init__(self, thresholds: MlOpsGateThresholds) -> None:
        self._thresholds = thresholds

    def evaluate(
        self,
        stage_metrics: Mapping[str, float],
        total_cost_binary_scores: Sequence[float],
        manifest_sha256: str,
        config_sha256: str,
        *,
        data_validated: bool = True,
        infra_reproducible: bool = True,
        monitoring_wired: bool = True,
    ) -> MlOpsPromotionDecision:
        """Compute bootstrap 95% CI plus ML Test Score pillars returning PROMOTE or BLOCK."""
        seller_cer = float(stage_metrics.get("seller_cer", 1.0))
        seller_em = float(stage_metrics.get("seller_exact_match", 0.0))
        ts_em = float(stage_metrics.get("timestamp_exact_match", 0.0))
        cost_em = float(stage_metrics.get("total_cost_exact_match", 0.0))
        doc_em = float(stage_metrics.get("document_exact_match", 0.0))
        fail_ratio = float(stage_metrics.get("failure_ratio", 1.0))
        p95_ms = float(stage_metrics.get("extraction_p95_ms", math.inf))

        failures: list[str] = []
        if len(manifest_sha256) != 64 or len(config_sha256) != 64:
            failures.append("Missing 64-char SHA-256 provenance digest")
        if seller_cer > self._thresholds.max_seller_cer:
            failures.append(f"seller_cer {seller_cer:.4f} > {self._thresholds.max_seller_cer}")
        if seller_em < self._thresholds.min_seller_exact_match:
            failures.append(
                f"seller_exact_match {seller_em:.4f} < {self._thresholds.min_seller_exact_match}"
            )
        if ts_em < self._thresholds.min_timestamp_exact_match:
            failures.append(
                f"timestamp_exact_match {ts_em:.4f} < {self._thresholds.min_timestamp_exact_match}"
            )
        if cost_em < self._thresholds.min_total_cost_exact_match:
            failures.append(
                f"total_cost_exact_match {cost_em:.4f} < "
                f"{self._thresholds.min_total_cost_exact_match}"
            )
        if doc_em < self._thresholds.min_document_exact_match:
            failures.append(
                f"document_exact_match {doc_em:.4f} < {self._thresholds.min_document_exact_match}"
            )
        if fail_ratio > self._thresholds.max_failure_ratio:
            failures.append(
                f"failure_ratio {fail_ratio:.4f} > {self._thresholds.max_failure_ratio}"
            )
        if p95_ms > self._thresholds.max_extraction_p95_ms:
            failures.append(
                f"extraction_p95_ms {p95_ms:.2f} > {self._thresholds.max_extraction_p95_ms}"
            )

        ci_low, ci_high = self._bootstrap_ci_95(total_cost_binary_scores)
        model_ok = len(failures) == 0
        pillars = {
            "data_validation": data_validated,
            "model_evaluation": model_ok,
            "infrastructure_reproducibility": infra_reproducible,
            "production_monitoring": monitoring_wired,
        }
        if not all(pillars.values()) and model_ok:
            failures.append("One or more ML Test Score readiness pillars failed")

        return MlOpsPromotionDecision(
            decision="PROMOTE" if not failures else "BLOCK",
            manifest_sha256=manifest_sha256,
            config_sha256=config_sha256,
            metrics={
                "seller_cer": round(seller_cer, 4),
                "seller_exact_match": round(seller_em, 4),
                "timestamp_exact_match": round(ts_em, 4),
                "total_cost_exact_match": round(cost_em, 4),
                "document_exact_match": round(doc_em, 4),
                "failure_ratio": round(fail_ratio, 4),
                "extraction_p95_ms": round(p95_ms, 2),
            },
            total_cost_ci_95=(round(ci_low, 4), round(ci_high, 4)),
            ml_test_score_pillars=pillars,
            failed_checks=tuple(failures),
        )

    def enforce(
        self,
        stage_metrics: Mapping[str, float],
        total_cost_binary_scores: Sequence[float],
        manifest_sha256: str,
        config_sha256: str,
    ) -> MlOpsPromotionDecision:
        """Evaluate candidate run raising MlOpsGateError when promotion is blocked."""
        verdict = self.evaluate(
            stage_metrics=stage_metrics,
            total_cost_binary_scores=total_cost_binary_scores,
            manifest_sha256=manifest_sha256,
            config_sha256=config_sha256,
        )
        if verdict.decision != "PROMOTE":
            raise MlOpsGateError("; ".join(verdict.failed_checks))
        return verdict

    def _bootstrap_ci_95(self, scores: Sequence[float]) -> tuple[float, float]:
        if not scores:
            return (0.0, 0.0)
        rng = random.Random(self._thresholds.random_seed)
        n = len(scores)
        means: list[float] = []
        for _ in range(self._thresholds.bootstrap_resamples):
            sample_mean = sum(scores[rng.randrange(n)] for _ in range(n)) / n
            means.append(sample_mean)
        means.sort()
        low_idx = max(0, int(0.025 * len(means)))
        high_idx = min(len(means) - 1, int(0.975 * len(means)))
        return (means[low_idx], means[high_idx])
