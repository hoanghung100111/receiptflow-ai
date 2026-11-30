"""Cross-field receipt verification service checking completeness plus Decimal arithmetic."""

from collections.abc import Sequence
from decimal import Decimal

from receiptflow.domain.enums import RiskFlag
from receiptflow.domain.normalization import ReceiptFieldNormalizer
from receiptflow.domain.value_objects import NormalizationLexicon, VerificationSummary


class ReceiptVerificationService:
    """Inspects normalized fields against OCR lines for ambiguity or math mismatches."""

    def __init__(
        self,
        lexicon: NormalizationLexicon,
        normalizer: ReceiptFieldNormalizer,
        min_sharpness_score: float = 45.0,
    ) -> None:
        self._lexicon = lexicon
        self._normalizer = normalizer
        self._min_sharpness = min_sharpness_score

    def verify(
        self,
        *,
        seller_normalized: str | None,
        timestamp_normalized: str | None,
        total_cost_normalized: Decimal | int | None,
        spatial_lines_text: Sequence[str],
        sharpness_score: float,
        is_duplicate_image: bool,
    ) -> VerificationSummary:
        """Compute risk flags plus candidate payable amounts for human review."""
        total_dec = (
            Decimal(total_cost_normalized)
            if isinstance(total_cost_normalized, int)
            else total_cost_normalized
        )
        flags: list[RiskFlag] = []
        if not seller_normalized:
            flags.append(RiskFlag.MISSING_SELLER)
        if not timestamp_normalized:
            flags.append(RiskFlag.MISSING_TIMESTAMP)
        if total_dec is None:
            flags.append(RiskFlag.MISSING_TOTAL_COST)
        if sharpness_score < self._min_sharpness:
            flags.append(RiskFlag.LOW_IMAGE_CLARITY)
        if is_duplicate_image:
            flags.append(RiskFlag.DUPLICATE_IMAGE)

        subtotal_val: Decimal | None = None
        discount_val = Decimal("0")
        tax_val = Decimal("0")
        total_candidates: list[Decimal] = []
        all_line_amounts: list[Decimal] = []

        for raw_line in spatial_lines_text:
            lowered = raw_line.lower()
            amounts = self._normalizer.extract_line_amounts(raw_line)
            if not amounts:
                continue
            line_amount = amounts[-1]
            all_line_amounts.append(line_amount)

            if self._contains_any(lowered, self._lexicon.non_total_cash_keywords):
                continue
            if self._contains_any(lowered, self._lexicon.total_line_keywords):
                total_candidates.append(line_amount)
            elif self._contains_any(lowered, self._lexicon.subtotal_keywords):
                subtotal_val = line_amount
            elif self._contains_any(lowered, self._lexicon.discount_keywords):
                discount_val = line_amount
            elif self._contains_any(lowered, self._lexicon.tax_keywords):
                tax_val = line_amount

        distinct_totals = sorted(set(total_candidates))
        if subtotal_val is not None and total_dec is not None:
            expected_total = subtotal_val - discount_val + tax_val
            if expected_total >= Decimal("0") and expected_total != total_dec:
                flags.append(RiskFlag.ARITHMETIC_MISMATCH)

        if total_dec is not None:
            if len(distinct_totals) > 1 or (distinct_totals and total_dec not in distinct_totals):
                flags.append(RiskFlag.AMBIGUOUS_AMOUNT)
        elif len(set(all_line_amounts)) > 1:
            flags.append(RiskFlag.AMBIGUOUS_AMOUNT)

        candidate_pool = distinct_totals if distinct_totals else sorted(set(all_line_amounts))
        return VerificationSummary(
            risk_flags=tuple(dict.fromkeys(flags)),
            candidate_amounts=tuple(candidate_pool),
        )

    @staticmethod
    def _contains_any(text: str, keywords: Sequence[str]) -> bool:
        return any(kw in text for kw in keywords)
