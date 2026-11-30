"""Deterministic normalizer converting multi-currency receipt amounts, dates, text."""

import re
from datetime import datetime
from decimal import Decimal, InvalidOperation

from receiptflow.domain.value_objects import NormalizationLexicon, NormalizedAmountResult

_WHITESPACE_RE = re.compile(r"\s+")
_OCR_ZERO_FIX_RE = re.compile(r"(?<=\d)[oO](?=[\d.,\sđdDVvKk]|$)")
_VN_THOUSAND_ZERO_CENTS_RE = re.compile(r"^(\d{1,3}(?:\.\d{3})+),00$")
_STANDARD_DECIMAL_CENTS_RE = re.compile(r"^(\d{1,3}(?:,\d{3})*|\d+)\.(\d{1,2})$")
_EURO_DECIMAL_CENTS_RE = re.compile(r"^(\d{1,3}(?:\.\d{3})*|\d+),(\d{1,2})$")
_THOUSAND_GROUP_RE = re.compile(r"^\d{1,3}(?:[.,]\d{3})+$")
_PLAIN_INT_RE = re.compile(r"^\d+$")
_SHORTHAND_RE = re.compile(r"^(\d+(?:[.,]\d+)?)\s*([a-zA-Zàáảãạăắằẳẵặâấầẩẫậđèéẻẽẹêếềểễệìíỉĩị]+)$")

_DATETIME_PATTERNS: tuple[tuple[str, bool], ...] = (
    ("%Y-%m-%dT%H:%M:%S", True),
    ("%Y-%m-%d %H:%M:%S", True),
    ("%Y-%m-%dT%H:%M", True),
    ("%Y-%m-%d %H:%M", True),
    ("%d/%m/%Y - %H:%M:%S", True),
    ("%d/%m/%Y - %H:%M", True),
    ("%d/%m/%Y %H:%M:%S", True),
    ("%d/%m/%Y %H:%M", True),
    ("%d-%m-%Y %H:%M:%S", True),
    ("%d-%m-%Y %H:%M", True),
    ("%d.%m.%Y %H:%M", True),
    ("%d/%m/%y %H:%M", True),
    ("%d-%m-%y %H:%M", True),
    ("%Y-%m-%d", False),
    ("%Y/%m/%d", False),
    ("%d/%m/%Y", False),
    ("%d-%m-%Y", False),
    ("%d.%m.%Y", False),
    ("%d/%m/%y", False),
    ("%d-%m-%y", False),
    ("%d.%m.%y", False),
    ("%d %b %Y", False),
    ("%d-%b-%Y", False),
    ("%d %b %y", False),
    ("%d-%b-%y", False),
    ("%d %B %Y", False),
)


class ReceiptFieldNormalizer:
    """Normalizes raw OCR or LLM receipt strings across SROIE (MYR) plus Vietnamese (VND)."""

    def __init__(self, lexicon: NormalizationLexicon, default_currency: str = "VND") -> None:
        self._lexicon = lexicon
        self._default_currency = default_currency

    def normalize_amount(self, raw_value: str | None) -> NormalizedAmountResult:
        """Parse decimal MYR/USD or integer VND strings into exact Decimal."""
        if raw_value is None or not raw_value.strip():
            return NormalizedAmountResult(raw_text=raw_value, amount=None, currency=None)

        cleaned = _WHITESPACE_RE.sub(" ", raw_value.strip())
        cleaned = _OCR_ZERO_FIX_RE.sub("0", cleaned)

        detected_currency = self._detect_currency(cleaned)
        numeric_part = self._strip_currency_tokens(cleaned)

        shorthand_match = _SHORTHAND_RE.match(numeric_part)
        if shorthand_match:
            num_token, suffix = shorthand_match.group(1), shorthand_match.group(2).lower()
            if suffix in self._lexicon.shorthand_thousand_suffixes:
                try:
                    scaled = (Decimal(num_token.replace(",", ".")) * Decimal("1000")).quantize(
                        Decimal("1")
                    )
                    return NormalizedAmountResult(
                        raw_text=raw_value,
                        amount=scaled,
                        currency=detected_currency or "VND",
                    )
                except InvalidOperation:
                    return NormalizedAmountResult(
                        raw_text=raw_value, amount=None, currency=detected_currency
                    )

        numeric_compact = numeric_part.replace(" ", "")
        vn_zero_cents = _VN_THOUSAND_ZERO_CENTS_RE.match(numeric_compact)
        if vn_zero_cents:
            digits = vn_zero_cents.group(1).replace(".", "")
            return NormalizedAmountResult(
                raw_text=raw_value,
                amount=Decimal(digits),
                currency=detected_currency or self._default_currency,
            )

        std_dec = _STANDARD_DECIMAL_CENTS_RE.match(numeric_compact)
        if std_dec:
            whole_digits = std_dec.group(1).replace(",", "")
            frac_digits = std_dec.group(2).ljust(2, "0")
            inferred_curr = detected_currency or (
                "MYR" if self._default_currency == "MYR" else self._default_currency
            )
            return NormalizedAmountResult(
                raw_text=raw_value,
                amount=Decimal(f"{whole_digits}.{frac_digits}"),
                currency=inferred_curr,
            )

        euro_dec = _EURO_DECIMAL_CENTS_RE.match(numeric_compact)
        if euro_dec:
            whole_digits = euro_dec.group(1).replace(".", "")
            frac_digits = euro_dec.group(2).ljust(2, "0")
            return NormalizedAmountResult(
                raw_text=raw_value,
                amount=Decimal(f"{whole_digits}.{frac_digits}"),
                currency=detected_currency or self._default_currency,
            )

        if _THOUSAND_GROUP_RE.match(numeric_compact):
            digits_only = numeric_compact.replace(".", "").replace(",", "")
            return NormalizedAmountResult(
                raw_text=raw_value,
                amount=Decimal(digits_only),
                currency=detected_currency or self._default_currency,
            )

        if _PLAIN_INT_RE.match(numeric_compact):
            return NormalizedAmountResult(
                raw_text=raw_value,
                amount=Decimal(numeric_compact),
                currency=detected_currency or self._default_currency,
            )

        return NormalizedAmountResult(raw_text=raw_value, amount=None, currency=detected_currency)

    def normalize_timestamp(self, raw_value: str | None) -> str | None:
        """Convert SROIE or Vietnamese receipt dates into canonical ISO-8601."""
        if raw_value is None or not raw_value.strip():
            return None

        cleaned = _WHITESPACE_RE.sub(" ", raw_value.strip())
        cleaned = re.sub(r"^(ngày|ngay|date)\s*:?\s*", "", cleaned, flags=re.IGNORECASE)
        if cleaned.endswith("Z"):
            cleaned = cleaned[:-1]

        candidates = (cleaned, cleaned.title())
        for candidate in candidates:
            for pattern, has_time in _DATETIME_PATTERNS:
                try:
                    parsed = datetime.strptime(candidate, pattern)
                    return parsed.strftime("%Y-%m-%dT%H:%M:%S" if has_time else "%Y-%m-%d")
                except ValueError:
                    continue
        return None

    def normalize_text_display(self, raw_value: str | None) -> str | None:
        """Collapse redundant whitespace while preserving original casing."""
        if raw_value is None:
            return None
        collapsed = _WHITESPACE_RE.sub(" ", raw_value.strip())
        return collapsed if collapsed else None

    def normalize_seller_for_eval(self, raw_value: str | None) -> str | None:
        """Canonicalize seller name into lowercase trimmed form for exact-match scoring."""
        display = self.normalize_text_display(raw_value)
        return display.lower() if display is not None else None

    def extract_line_amounts(self, line_text: str) -> list[Decimal]:
        """Extract plausible decimal (MYR/USD) or thousand-grouped (VND) monetary values."""
        candidates = re.findall(
            r"(?:RM|MYR|\$)?\s*\d{1,3}(?:,\d{3})*\.\d{2}\b"
            r"|\d{1,3}(?:[.,]\d{3})+(?:,00)?(?:\s*(?:đ|d|vnđ|vnd))?"
            r"|\d+\s*(?:k|nghìn|nghin)\b",
            line_text,
            flags=re.IGNORECASE,
        )
        amounts: list[Decimal] = []
        for token in candidates:
            parsed = self.normalize_amount(token)
            if parsed.amount is not None and parsed.amount > Decimal("0"):
                amounts.append(parsed.amount)
        return amounts

    def _detect_currency(self, text: str) -> str | None:
        lowered = text.lower()
        for alias, canonical in sorted(
            self._lexicon.currency_aliases.items(),
            key=lambda item: len(item[0]),
            reverse=True,
        ):
            if alias == "$":
                if "$" in lowered:
                    return canonical
            elif re.search(rf"(?<!\w){re.escape(alias)}(?!\w)", lowered) or lowered.endswith(alias):
                return canonical
        return None

    def _strip_currency_tokens(self, text: str) -> str:
        stripped = text
        for alias in sorted(self._lexicon.currency_aliases, key=len, reverse=True):
            if alias == "$":
                stripped = stripped.replace("$", " ")
            else:
                stripped = re.sub(
                    rf"(?i)(?<!\w){re.escape(alias)}(?!\w)|{re.escape(alias)}$",
                    " ",
                    stripped,
                )
        return stripped.strip(" :+-=")
