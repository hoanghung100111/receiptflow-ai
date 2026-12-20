"""Structured SIEM/SOC security event emitter with secret redaction ring buffer."""

import json
import logging
import threading
from collections import deque
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from typing import Literal

from receiptflow.domain.security_guardrails import redact_sensitive_text

SocSeverity = Literal["LOW", "MEDIUM", "HIGH", "CRITICAL"]

_SOC_LOGGER = logging.getLogger("receiptflow.soc")


@dataclass(frozen=True)
class SocSecurityEvent:
    """Normalized SIEM security event payload conforming to OWASP A09:2025."""

    timestamp_utc: str
    event_type: str
    severity: SocSeverity
    path: str
    source_ip: str
    correlation_id: str
    detail: str
    actor_id: str = "anonymous"


class SocSecurityLogger:
    """Emits redacted JSON security alerts to SIEM stdout and retains recent audit ring."""

    def __init__(self, *, max_recent_events: int = 200) -> None:
        self._lock = threading.Lock()
        self._recent: deque[SocSecurityEvent] = deque(maxlen=max_recent_events)

    def emit(
        self,
        *,
        event_type: str,
        severity: SocSeverity,
        path: str,
        source_ip: str,
        correlation_id: str,
        detail: str,
        actor_id: str = "anonymous",
    ) -> SocSecurityEvent:
        """Record and log a sanitized SOC security event."""
        event = SocSecurityEvent(
            timestamp_utc=datetime.now(UTC).isoformat(),
            event_type=event_type,
            severity=severity,
            path=redact_sensitive_text(path),
            source_ip=source_ip,
            correlation_id=correlation_id,
            detail=redact_sensitive_text(detail)[:300],
            actor_id=actor_id,
        )
        with self._lock:
            self._recent.appendleft(event)
        payload = {"soc_event": True, **asdict(event)}
        _SOC_LOGGER.warning(json.dumps(payload, ensure_ascii=False))
        return event

    def list_recent(self, *, limit: int = 50) -> list[dict[str, str]]:
        """Return newest SOC security events for System Admin Console triage."""
        with self._lock:
            items = list(self._recent)[: max(1, limit)]
        return [asdict(ev) for ev in items]


DEFAULT_SOC_LOGGER = SocSecurityLogger()
