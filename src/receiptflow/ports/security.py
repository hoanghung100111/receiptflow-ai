"""Authentication, anti-replay webhook signature verification, rate-limiting port protocols."""

from typing import Protocol

from receiptflow.domain.value_objects import AuthenticatedActor


class AuthenticatorPort(Protocol):
    """Verifies bearer tokens plus inbound webhook HMAC signatures."""

    def authenticate_bearer(self, authorization_header: str | None) -> AuthenticatedActor:
        """Resolve verified actor from HTTP Authorization header."""

    def verify_webhook_signature(
        self,
        raw_body: bytes,
        signature_header: str | None,
        *,
        timestamp_header: str | None = None,
        signature_v2_header: str | None = None,
    ) -> None:
        """Validate HMAC-SHA256 signature on inbound callbacks with optional anti-replay."""


class RateLimiterPort(Protocol):
    """Sliding-window quota enforcement contract."""

    def check_quota(self, bucket_key: str, limit_per_window: int) -> None:
        """Raise RateLimitExceededError when caller exceeds allowed rate."""
