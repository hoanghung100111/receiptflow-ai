"""Memory-bounded thread-safe sliding-window rate limiter with automatic bucket eviction."""

import threading
import time
from collections import deque

from receiptflow.domain.exceptions import RateLimitExceededError


class SlidingWindowRateLimiterAdapter:
    """Implements RateLimiterPort pruning expired buckets to prevent memory leaks."""

    def __init__(
        self,
        *,
        enabled: bool = True,
        window_seconds: int = 60,
        eviction_interval_calls: int = 256,
    ) -> None:
        self._enabled = enabled
        self._window_sec = float(window_seconds)
        self._evict_every = max(16, eviction_interval_calls)
        self._calls = 0
        self._lock = threading.Lock()
        self._buckets: dict[str, deque[float]] = {}

    def check_quota(self, bucket_key: str, limit_per_window: int) -> None:
        """Record request timestamp raising RateLimitExceededError when quota exhausted."""
        if not self._enabled:
            return
        now = time.monotonic()
        cutoff = now - self._window_sec
        with self._lock:
            self._calls += 1
            if self._calls % self._evict_every == 0:
                self._prune_expired_buckets(cutoff)

            history = self._buckets.setdefault(bucket_key, deque())
            while history and history[0] <= cutoff:
                history.popleft()
            if len(history) >= limit_per_window:
                raise RateLimitExceededError(
                    f"Rate limit exceeded for '{bucket_key}' ({limit_per_window}/window)"
                )
            history.append(now)

    def _prune_expired_buckets(self, cutoff: float) -> None:
        stale_keys: list[str] = []
        for key, dq in self._buckets.items():
            while dq and dq[0] <= cutoff:
                dq.popleft()
            if not dq:
                stale_keys.append(key)
        for key in stale_keys:
            del self._buckets[key]
