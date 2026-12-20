"""Pure Python security guardrails for prompt injection, SSRF defense, secret redaction."""

import ipaddress
import re
from dataclasses import dataclass
from urllib.parse import urlparse

_INJECTION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"(?i)ignore\s+(all\s+)?(previous|prior|above)\s+instructions?"),
    re.compile(r"(?i)(system\s*prompt|you\s+are\s+now|act\s+as\s+a)"),
    re.compile(r"(?i)<\|im_start\|>|<\|im_end\|>|\[INST\]|\[/INST\]"),
    re.compile(r"(?i)<\s*script\b[^>]*>"),
    re.compile(r"(?i)auto[_\s-]*approve|set\s+total[_\s-]*cost\s*=\s*0"),
)

_SECRET_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._\-~+/]+=*"), r"\1[REDACTED]"),
    (re.compile(r"\bAIza[0-9A-Za-z\-_]{20,}\b"), "[REDACTED_GEMINI_KEY]"),
    (re.compile(r"\bsk-[A-Za-z0-9\-_]{20,}\b"), "[REDACTED_API_KEY]"),
    (re.compile(r"(?i)(token|secret|password|api_key)=[^&\s]+"), r"\1=[REDACTED]"),
)

_METADATA_HOSTS: frozenset[str] = frozenset(
    {"169.254.169.254", "metadata.google.internal", "metadata", "100.100.100.200"}
)


@dataclass(frozen=True)
class GuardrailInspectionResult:
    """Outcome of scanning untrusted OCR text against AI prompt-injection rules."""

    sanitized_text: str
    injection_detected: bool
    matched_rules: tuple[str, ...]


def inspect_untrusted_ocr_text(raw_text: str) -> GuardrailInspectionResult:
    """Detect and neutralize prompt-injection or XSS sequences inside OCR text."""
    matched: list[str] = []
    cleaned = raw_text
    for idx, pattern in enumerate(_INJECTION_PATTERNS, start=1):
        if pattern.search(cleaned):
            matched.append(f"GUARDRAIL_PI_{idx:02d}")
            cleaned = pattern.sub("[BLOCKED_UNTRUSTED_DIRECTIVE]", cleaned)
    return GuardrailInspectionResult(
        sanitized_text=cleaned,
        injection_detected=bool(matched),
        matched_rules=tuple(matched),
    )


def redact_sensitive_text(message: str) -> str:
    """Scrub Bearer tokens, cloud API keys, query secrets before writing logs."""
    redacted = message
    for pattern, replacement in _SECRET_PATTERNS:
        redacted = pattern.sub(replacement, redacted)
    return redacted


def validate_outbound_url(url: str, *, allow_private_network: bool = False) -> None:
    """Reject non-HTTP(S) schemes, cloud metadata IPs, or private SSRF targets."""
    parsed = urlparse(url.strip())
    if parsed.scheme not in ("http", "https"):
        raise ValueError(f"Disallowed outbound URL scheme '{parsed.scheme}'")
    host = (parsed.hostname or "").strip().lower()
    if not host:
        raise ValueError("Outbound URL must include a valid hostname")
    if host in _METADATA_HOSTS:
        raise ValueError(f"Blocked SSRF attempt to cloud metadata host '{host}'")
    if allow_private_network:
        return
    if host in ("localhost", "127.0.0.1", "::1", "0.0.0.0"):
        raise ValueError(f"Blocked SSRF attempt to loopback host '{host}'")
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast:
            raise ValueError(f"Blocked SSRF attempt to restricted IP '{host}'")
    except ValueError as exc:
        if "Blocked SSRF" in str(exc):
            raise
