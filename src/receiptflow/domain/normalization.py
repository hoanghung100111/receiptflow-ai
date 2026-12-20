"""Deterministic NFC normalizer converting multi-currency receipt amounts, dates, text."""

import re
import unicodedata
from collections.abc import Mapping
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
_SHORTHAND_RE = re.compile(
    r"^(\d+(?:[.,]\d+)?)\s*([a-zA-Zàáảãạăắằẳẵặâấầẩẫậđèéẻẽẹêếềểễệìíỉĩịòóỏõọôốồổỗộơớờởỡợùúủũụưứừửữựỳýỷỹỵ]+)$"
)
_MILLION_SUFFIXES: frozenset[str] = frozenset({"tr", "triệu", "trieu", "m"})
_DEFAULT_FX_TO_VND: dict[str, Decimal] = {
    "VND": Decimal("1"),
    "MYR": Decimal("5700"),
    "USD": Decimal("25400"),
}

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

        nfc_raw = unicodedata.normalize("NFC", raw_value.strip())
        cleaned = _WHITESPACE_RE.sub(" ", nfc_raw)
        cleaned = _OCR_ZERO_FIX_RE.sub("0", cleaned)

        detected_currency = self._detect_currency(cleaned)
        numeric_part = self._strip_currency_tokens(cleaned)

        shorthand_match = _SHORTHAND_RE.match(numeric_part)
        if shorthand_match:
            num_token, suffix = shorthand_match.group(1), shorthand_match.group(2).casefold()
            multiplier: Decimal | None = None
            if suffix in self._lexicon.shorthand_thousand_suffixes:
                multiplier = Decimal("1000")
            elif suffix in _MILLION_SUFFIXES:
                multiplier = Decimal("1000000")
            if multiplier is not None:
                try:
                    scaled = (Decimal(num_token.replace(",", ".")) * multiplier).quantize(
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
            dec_val = Decimal(f"{whole_digits}.{frac_digits}")
            suspicious_vnd = detected_currency == "VND" and dec_val < Decimal("1000")
            return NormalizedAmountResult(
                raw_text=raw_value,
                amount=dec_val,
                currency=inferred_curr,
                is_suspicious_scale=suspicious_vnd,
            )

        euro_dec = _EURO_DECIMAL_CENTS_RE.match(numeric_compact)
        if euro_dec:
            whole_digits = euro_dec.group(1).replace(".", "")
            frac_digits = euro_dec.group(2).ljust(2, "0")
            curr = detected_currency or self._default_currency
            dec_val = Decimal(f"{whole_digits}.{frac_digits}")
            suspicious_vnd = detected_currency == "VND" and dec_val < Decimal("1000")
            return NormalizedAmountResult(
                raw_text=raw_value,
                amount=dec_val,
                currency=curr,
                is_suspicious_scale=suspicious_vnd,
            )

        if _THOUSAND_GROUP_RE.match(numeric_compact):
            digits_only = numeric_compact.replace(".", "").replace(",", "")
            return NormalizedAmountResult(
                raw_text=raw_value,
                amount=Decimal(digits_only),
                currency=detected_currency or self._default_currency,
            )

        if _PLAIN_INT_RE.match(numeric_compact):
            int_val = Decimal(numeric_compact)
            suspicious_vnd = detected_currency == "VND" and Decimal("0") < int_val < Decimal("500")
            return NormalizedAmountResult(
                raw_text=raw_value,
                amount=int_val,
                currency=detected_currency or self._default_currency,
                is_suspicious_scale=suspicious_vnd,
            )

        return NormalizedAmountResult(raw_text=raw_value, amount=None, currency=detected_currency)

    def normalize_timestamp(self, raw_value: str | None) -> str | None:
        """Convert SROIE or Vietnamese receipt dates into canonical ISO-8601."""
        if raw_value is None or not raw_value.strip():
            return None

        cleaned = _WHITESPACE_RE.sub(" ", unicodedata.normalize("NFC", raw_value.strip()))
        cleaned = re.sub(r"^(ngày|ngay|date)\s*:?\s*", "", cleaned, flags=re.IGNORECASE)
        if cleaned.endswith("Z"):
            cleaned = cleaned[:-1]
        if "+" in cleaned and "T" in cleaned:
            cleaned = cleaned.split("+", maxsplit=1)[0]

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
        """Apply Unicode NFC normalization collapsing redundant whitespace."""
        if raw_value is None:
            return None
        nfc = unicodedata.normalize("NFC", raw_value.strip())
        collapsed = _WHITESPACE_RE.sub(" ", nfc)
        return collapsed if collapsed else None

    def normalize_seller_for_eval(self, raw_value: str | None) -> str | None:
        """Canonicalize seller name into NFC casefolded form for exact-match scoring."""
        display = self.normalize_text_display(raw_value)
        return display.casefold() if display is not None else None

    def compute_base_vnd(
        self,
        amount: Decimal | None,
        currency: str | None,
        fx_rates: Mapping[str, Decimal] | None = None,
    ) -> tuple[Decimal, Decimal | None]:
        """Resolve exchange rate to VND paired with converted base VND amount."""
        curr = (currency or self._default_currency or "VND").upper()
        table = dict(_DEFAULT_FX_TO_VND)
        if fx_rates:
            table.update({k.upper(): v for k, v in fx_rates.items()})
        rate = table.get(curr, Decimal("1"))
        if amount is None:
            return rate, None
        return rate, (amount * rate).quantize(Decimal("0.01"))

    def extract_line_amounts(self, line_text: str) -> list[Decimal]:
        """Extract plausible decimal (MYR/USD) or thousand-grouped (VND) monetary values."""
        nfc_line = unicodedata.normalize("NFC", line_text)
        candidates = re.findall(
            r"(?:RM|MYR|\$)?\s*\d{1,3}(?:,\d{3})*\.\d{2}\b"
            r"|\d{1,3}(?:[.,]\d{3})+(?:,00)?(?:\s*(?:đ|d|vnđ|vnd))?"
            r"|\d+\s*(?:k|nghìn|nghin)\b",
            nfc_line,
            flags=re.IGNORECASE,
        )
        amounts: list[Decimal] = []
        for token in candidates:
            parsed = self.normalize_amount(token)
            if parsed.amount is not None and parsed.amount > Decimal("0"):
                amounts.append(parsed.amount)
        return amounts

    def _detect_currency(self, text: str) -> str | None:
        lowered = unicodedata.normalize("NFC", text).casefold()
        for alias, canonical in sorted(
            self._lexicon.currency_aliases.items(),
            key=lambda item: len(item[0]),
            reverse=True,
        ):
            norm_alias = unicodedata.normalize("NFC", alias).casefold()
            if norm_alias == "$":
                if "$" in lowered:
                    return canonical
            elif re.search(rf"(?<!\w){re.escape(norm_alias)}(?!\w)", lowered) or lowered.endswith(
                norm_alias
            ):
                return canonical
        return None

    def _strip_currency_tokens(self, text: str) -> str:
        stripped = text
        for alias in sorted(self._lexicon.currency_aliases, key=len, reverse=True):
            norm_alias = unicodedata.normalize("NFC", alias)
            if norm_alias == "$":
                stripped = stripped.replace("$", " ")
            else:
                stripped = re.sub(
                    rf"(?i)(?<!\w){re.escape(norm_alias)}(?!\w)|{re.escape(norm_alias)}$",
                    " ",
                    stripped,
                )
        return stripped.strip(" :+-=")
