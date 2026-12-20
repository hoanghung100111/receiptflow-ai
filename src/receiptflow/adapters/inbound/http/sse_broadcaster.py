"""Shared single-flight SSE summary cache with single-use opaque stream ticket store."""

import asyncio
import secrets
import threading
import time
from collections.abc import Awaitable, Callable
from typing import Any

from receiptflow.domain.exceptions import AuthenticationError


class SseTicketStore:
    """Issues short-lived single-use opaque tickets so SSE URLs never expose Bearer JWTs."""

    def __init__(self, *, ttl_seconds: float = 30.0, max_tickets: int = 2048) -> None:
        self._ttl = ttl_seconds
        self._max = max(64, max_tickets)
        self._lock = threading.Lock()
        self._tickets: dict[str, tuple[float, str]] = {}

    def issue(self, user_id: str) -> str:
        """Mint a cryptographically random opaque ticket bound to user_id."""
        now = time.monotonic()
        ticket = secrets.token_urlsafe(32)
        with self._lock:
            if len(self._tickets) >= self._max:
                self._prune(now)
            self._tickets[ticket] = (now + self._ttl, user_id)
        return ticket

    def consume(self, ticket: str | None) -> str:
        """Consume a valid non-expired ticket once, returning bound user_id."""
        if not ticket or not ticket.strip():
            raise AuthenticationError("Missing SSE stream ticket")
        now = time.monotonic()
        with self._lock:
            entry = self._tickets.pop(ticket.strip(), None)
        if entry is None or entry[0] <= now:
            raise AuthenticationError("Invalid or expired SSE stream ticket")
        return entry[1]

    def _prune(self, now: float) -> None:
        expired = [k for k, (exp, _) in self._tickets.items() if exp <= now]
        for k in expired:
            del self._tickets[k]
        if len(self._tickets) >= self._max:
            for k in list(self._tickets.keys())[: len(self._tickets) // 2]:
                del self._tickets[k]


class SharedSpendSummaryCache:
    """Single-flight TTL cache preventing N concurrent SSE tabs from storming PostgreSQL."""

    def __init__(self, *, ttl_seconds: float = 2.5) -> None:
        self._ttl = ttl_seconds
        self._lock = asyncio.Lock()
        self._expires_at = 0.0
        self._cached: dict[str, Any] | None = None

    async def get_or_refresh(
        self, fetcher: Callable[[], Awaitable[dict[str, Any]]]
    ) -> dict[str, Any]:
        """Return cached summary if fresh, else coalesce concurrent callers into one query."""
        now = time.monotonic()
        if self._cached is not None and now < self._expires_at:
            return self._cached
        async with self._lock:
            now = time.monotonic()
            if self._cached is not None and now < self._expires_at:
                return self._cached
            data = await fetcher()
            self._cached = data
            self._expires_at = time.monotonic() + self._ttl
            return data
