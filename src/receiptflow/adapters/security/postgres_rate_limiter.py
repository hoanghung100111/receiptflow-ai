"""Multi-replica distributed rate limiter backed by PostgreSQL UNLOGGED rate_limit_window."""

import time
from typing import Any

from receiptflow.adapters.security.sliding_window_rate_limiter import (
    SlidingWindowRateLimiterAdapter,
)
from receiptflow.domain.exceptions import RateLimitExceededError


class PostgresUnloggedRateLimiterAdapter:
    """Enforces shared quota across API replicas via UNLOGGED TABLE rate_limit_window."""

    def __init__(
        self,
        *,
        dsn: str,
        enabled: bool = True,
        window_seconds: int = 60,
    ) -> None:
        self._dsn = dsn
        self._enabled = enabled
        self._window_sec = max(1, int(window_seconds))
        self._fallback = SlidingWindowRateLimiterAdapter(
            enabled=enabled, window_seconds=self._window_sec
        )

    def check_quota(self, bucket_key: str, limit_per_window: int) -> None:
        """Increment fixed-window counter in PostgreSQL UNLOGGED table atomically."""
        if not self._enabled:
            return
        window_start = int(time.time()) // self._window_sec * self._window_sec
        sql = (
            "INSERT INTO rate_limit_window (bucket_key, window_start, request_count) "
            "VALUES (%s, to_timestamp(%s), 1) "
            "ON CONFLICT (bucket_key, window_start) "
            "DO UPDATE SET request_count = rate_limit_window.request_count + 1 "
            "RETURNING request_count"
        )
        try:
            import psycopg

            with (
                psycopg.connect(self._dsn, autocommit=True, connect_timeout=2) as conn,
                conn.cursor() as cur,
            ):
                row: Any = cur.execute(sql, (bucket_key, window_start)).fetchone()
                count = int(row[0]) if row else 1
        except Exception:
            self._fallback.check_quota(bucket_key, limit_per_window)
            return

        if count > limit_per_window:
            raise RateLimitExceededError(
                f"Distributed rate limit exceeded for '{bucket_key}' ({limit_per_window}/window)"
            )
