"""Thread-safe Closed/Open/Half-Open circuit breaker isolating degraded Cloud AI providers."""

import threading
import time
from collections.abc import Callable
from enum import StrEnum


class CircuitState(StrEnum):
    """Finite state machine governing provider call admission."""

    CLOSED = "CLOSED"
    OPEN = "OPEN"
    HALF_OPEN = "HALF_OPEN"


class ProviderCircuitBreaker:
    """Fails fast when an upstream Cloud OCR/LLM provider trips consecutive retryable errors."""

    def __init__(
        self,
        *,
        failure_threshold: int = 5,
        recovery_timeout_seconds: float = 30.0,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self._threshold = max(1, failure_threshold)
        self._recovery_sec = max(0.0, recovery_timeout_seconds)
        self._clock = clock or time.monotonic
        self._lock = threading.Lock()
        self._state = CircuitState.CLOSED
        self._consecutive_failures = 0
        self._opened_at = 0.0

    @property
    def state(self) -> CircuitState:
        """Return current circuit state transitioning OPEN to HALF_OPEN after recovery window."""
        with self._lock:
            if (
                self._state == CircuitState.OPEN
                and (self._clock() - self._opened_at) >= self._recovery_sec
            ):
                self._state = CircuitState.HALF_OPEN
            return self._state

    def allow_request(self) -> bool:
        """Return True if a call to the protected provider should be attempted."""
        return self.state != CircuitState.OPEN

    def record_success(self) -> None:
        """Reset consecutive failure counter restoring CLOSED state."""
        with self._lock:
            self._consecutive_failures = 0
            self._state = CircuitState.CLOSED

    def record_failure(self) -> None:
        """Increment failure counter tripping OPEN state once threshold is reached."""
        with self._lock:
            self._consecutive_failures += 1
            if (
                self._state == CircuitState.HALF_OPEN
                or self._consecutive_failures >= self._threshold
            ):
                self._state = CircuitState.OPEN
                self._opened_at = self._clock()
