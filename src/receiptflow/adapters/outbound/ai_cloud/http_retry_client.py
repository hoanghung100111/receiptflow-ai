"""Resilient HTTP helper executing bounded retries with jitter plus Retry-After support."""

import random
import time
from typing import Any

import httpx

from receiptflow.domain.exceptions import ExternalDependencyError

_RETRYABLE_STATUS_CODES: frozenset[int] = frozenset({408, 429, 500, 502, 503, 504})


def post_json_with_bounded_retry(
    client: httpx.Client,
    url: str,
    *,
    headers: dict[str, str],
    json_payload: dict[str, Any],
    max_retries: int = 2,
    base_delay_seconds: float = 0.5,
) -> dict[str, Any]:
    """Send HTTP POST retrying transient 429/5xx or network timeouts with jitter."""
    last_exc: Exception | None = None
    total_attempts = max(1, max_retries + 1)

    for attempt in range(total_attempts):
        try:
            response = client.post(url, headers=headers, json=json_payload)
        except httpx.HTTPError as exc:
            last_exc = exc
            if attempt + 1 < total_attempts:
                _sleep_jitter(base_delay_seconds, attempt)
                continue
            raise ExternalDependencyError(
                f"Network error calling {url}: {exc}", retryable=True
            ) from exc

        if response.is_success:
            try:
                return dict(response.json())
            except ValueError as exc:
                raise ExternalDependencyError(
                    f"Malformed JSON response from {url}", retryable=False
                ) from exc

        status = response.status_code
        is_retryable = status in _RETRYABLE_STATUS_CODES
        if is_retryable and attempt + 1 < total_attempts:
            retry_after = response.headers.get("Retry-After")
            if retry_after is not None:
                try:
                    time.sleep(min(10.0, max(0.0, float(retry_after))))
                    continue
                except ValueError:
                    pass
            _sleep_jitter(base_delay_seconds, attempt)
            continue

        raise ExternalDependencyError(
            f"Upstream {url} returned HTTP {status}",
            retryable=is_retryable,
        )

    raise ExternalDependencyError(f"Exhausted retries calling {url}: {last_exc}", retryable=True)


def _sleep_jitter(base_delay: float, attempt: int) -> None:
    ceiling = min(8.0, base_delay * (2**attempt))
    time.sleep(ceiling * random.uniform(0.6, 1.0))
