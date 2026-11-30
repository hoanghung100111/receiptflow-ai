"""Thread-safe in-memory sliding-window rate limiter protecting expensive endpoints."""

import threading
import time
from collections import deque

from receiptflow.domain.exceptions import RateLimitExceededError


class SlidingWindowRateLimiterAdapter:
    """Implements RateLimiterPort tracking request timestamps per caller bucket."""

    def __init__(self, *, enabled: bool = True, window_seconds: int = 60) -> None:
        self._enabled = enabled
        self._window_sec = float(window_seconds)
        self._lock = threading.Lock()
        self._buckets: dict[str, deque[float]] = {}

    def check_quota(self, bucket_key: str, limit_per_window: int) -> None:
        """Record request timestamp raising RateLimitExceededError when quota exhausted."""
        if not self._enabled:
            return
        now = time.monotonic()
        cutoff = now - self._window_sec
        with self._lock:
            history = self._buckets.setdefault(bucket_key, deque())
            while history and history[0] <= cutoff:
                history.popleft()
            if len(history) >= limit_per_window:
                raise RateLimitExceededError(
                    f"Rate limit exceeded for '{bucket_key}' ({limit_per_window}/window)"
                )
            history.append(now)
