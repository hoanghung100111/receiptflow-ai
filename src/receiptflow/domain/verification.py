"""Cross-field receipt verification checking multi-line taxes, ambiguity, duplicates."""

import re
import unicodedata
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
        is_visual_dhash_duplicate: bool = False,
        is_semantic_duplicate: bool = False,
        is_suspicious_scale: bool = False,
        currency: str | None = "VND",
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
        if is_visual_dhash_duplicate:
            flags.append(RiskFlag.DUPLICATE_VISUAL_DHASH)
        if is_semantic_duplicate:
            flags.append(RiskFlag.DUPLICATE_SEMANTIC_RECEIPT)
        if is_suspicious_scale:
            flags.append(RiskFlag.SUSPICIOUS_VND_SCALE)
            flags.append(RiskFlag.AMBIGUOUS_AMOUNT)

        subtotal_val: Decimal | None = None
        discount_total = Decimal("0")
        tax_total = Decimal("0")
        has_discount = False
        has_tax = False
        total_candidates: list[Decimal] = []
        all_line_amounts: list[Decimal] = []

        for raw_line in spatial_lines_text:
            lowered = unicodedata.normalize("NFC", raw_line).casefold()
            amounts = self._normalizer.extract_line_amounts(raw_line)
            if not amounts:
                continue
            line_amount = amounts[-1]
            all_line_amounts.append(line_amount)

            if self._contains_word_keyword(lowered, self._lexicon.non_total_cash_keywords):
                continue
            if self._contains_word_keyword(lowered, self._lexicon.total_line_keywords):
                total_candidates.append(line_amount)
            elif self._contains_word_keyword(lowered, self._lexicon.subtotal_keywords):
                subtotal_val = line_amount
            elif self._contains_word_keyword(lowered, self._lexicon.discount_keywords):
                discount_total += abs(line_amount)
                has_discount = True
            elif self._contains_word_keyword(lowered, self._lexicon.tax_keywords):
                tax_total += line_amount
                has_tax = True

        distinct_totals = sorted(set(total_candidates))
        tolerance = (
            Decimal(self._lexicon.arithmetic_tolerance_vnd)
            if (currency or "VND").upper() == "VND"
            else Decimal(self._lexicon.arithmetic_tolerance_decimal)
        )

        if subtotal_val is not None and total_dec is not None:
            expected_total = subtotal_val - discount_total + tax_total
            if expected_total >= Decimal("0") and abs(expected_total - total_dec) > tolerance:
                flags.append(RiskFlag.ARITHMETIC_MISMATCH)

        if total_dec is not None:
            if len(distinct_totals) > 1 or (
                distinct_totals
                and all(abs(total_dec - cand) > tolerance for cand in distinct_totals)
            ):
                flags.append(RiskFlag.AMBIGUOUS_AMOUNT)
        elif len(set(all_line_amounts)) > 1:
            flags.append(RiskFlag.AMBIGUOUS_AMOUNT)

        candidate_pool = distinct_totals if distinct_totals else sorted(set(all_line_amounts))
        return VerificationSummary(
            risk_flags=tuple(dict.fromkeys(flags)),
            candidate_amounts=tuple(candidate_pool),
            subtotal_amount=subtotal_val,
            discount_amount=discount_total if has_discount else None,
            tax_amount=tax_total if has_tax else None,
        )

    @staticmethod
    def _contains_word_keyword(text: str, keywords: Sequence[str]) -> bool:
        for kw in keywords:
            norm_kw = unicodedata.normalize("NFC", kw).casefold().strip()
            if norm_kw and re.search(rf"(?<!\w){re.escape(norm_kw)}(?!\w)", text):
                return True
        return False
