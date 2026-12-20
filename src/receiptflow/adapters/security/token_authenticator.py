"""Bearer token authenticator paired with timestamp anti-replay HMAC webhook verification."""

import hashlib
import hmac
import json
import time
from decimal import Decimal

from receiptflow.domain.enums import UserRole
from receiptflow.domain.exceptions import AuthenticationError
from receiptflow.domain.value_objects import AuthenticatedActor

_DEFAULT_DEV_TOKENS: dict[str, AuthenticatedActor] = {
    "dev-submitter-token": AuthenticatedActor(
        user_id="11111111-1111-1111-1111-111111111111",
        role=UserRole.SUBMITTER,
    ),
    "dev-reviewer-token": AuthenticatedActor(
        user_id="22222222-2222-2222-2222-222222222222",
        role=UserRole.REVIEWER,
        approval_limit_vnd=Decimal("500000000"),
    ),
    "dev-admin-token": AuthenticatedActor(
        user_id="33333333-3333-3333-3333-333333333333",
        role=UserRole.ADMIN,
        approval_limit_vnd=Decimal("5000000000"),
        can_force_reclaim=True,
    ),
}


class TokenHmacAuthenticatorAdapter:
    """Implements AuthenticatorPort for REST users plus anti-replay HMAC webhooks."""

    def __init__(
        self,
        *,
        auth_enabled: bool = True,
        tokens_json: str = "{}",
        require_n8n_hmac: bool = True,
        n8n_webhook_secret: str | None = None,
        allow_dev_default_tokens: bool = False,
        max_webhook_skew_seconds: int = 300,
        default_approval_limit_vnd: Decimal = Decimal("500000000"),
    ) -> None:
        self._auth_enabled = auth_enabled
        self._require_hmac = require_n8n_hmac
        self._hmac_secret = n8n_webhook_secret
        self._max_skew = max_webhook_skew_seconds
        self._default_approval_limit = default_approval_limit_vnd
        self._token_map = self._parse_tokens(
            tokens_json, allow_dev_default_tokens, default_approval_limit_vnd
        )

    def authenticate_bearer(self, authorization_header: str | None) -> AuthenticatedActor:
        """Verify Authorization: Bearer <token> returning AuthenticatedActor."""
        if not self._auth_enabled:
            return AuthenticatedActor(
                user_id="00000000-0000-0000-0000-000000000000", role=UserRole.REVIEWER
            )

        if not authorization_header or not authorization_header.startswith("Bearer "):
            raise AuthenticationError("Missing Bearer token in Authorization header")

        raw_token = authorization_header.removeprefix("Bearer ").strip()
        actor = self._token_map.get(raw_token)
        if actor is None:
            raise AuthenticationError("Invalid or expired Bearer token")
        return actor

    def verify_webhook_signature(
        self,
        raw_body: bytes,
        signature_header: str | None,
        *,
        timestamp_header: str | None = None,
        signature_v2_header: str | None = None,
    ) -> None:
        """Verify HMAC-SHA256 webhook signature enforcing 300s anti-replay when timestamp sent."""
        if not self._require_hmac:
            return
        if not self._hmac_secret:
            raise AuthenticationError("Webhook HMAC verification enabled without configured secret")

        if timestamp_header is not None:
            try:
                ts_int = int(timestamp_header.strip())
            except ValueError as exc:
                raise AuthenticationError("Invalid X-ReceiptFlow-Timestamp header") from exc
            if abs(int(time.time()) - ts_int) > self._max_skew:
                raise AuthenticationError(
                    f"Webhook timestamp outside allowed {self._max_skew}s anti-replay window"
                )
            if signature_v2_header and signature_v2_header.startswith("sha256="):
                expected_v2 = (
                    "sha256="
                    + hmac.new(
                        self._hmac_secret.encode("utf-8"),
                        f"{ts_int}.".encode() + raw_body,
                        hashlib.sha256,
                    ).hexdigest()
                )
                if not hmac.compare_digest(expected_v2, signature_v2_header.strip()):
                    raise AuthenticationError("Invalid timestamped HMAC-SHA256 webhook signature")
                return

        if not signature_header or not signature_header.startswith("sha256="):
            raise AuthenticationError("Missing X-ReceiptFlow-Signature sha256 header")

        expected = (
            "sha256="
            + hmac.new(self._hmac_secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
        )
        if not hmac.compare_digest(expected, signature_header.strip()):
            raise AuthenticationError("Invalid n8n webhook HMAC signature")

    @staticmethod
    def _parse_tokens(
        tokens_json: str,
        allow_dev_defaults: bool,
        default_approval_limit_vnd: Decimal,
    ) -> dict[str, AuthenticatedActor]:
        parsed = json.loads(tokens_json) if tokens_json.strip() else {}
        mapping: dict[str, AuthenticatedActor] = {}
        for token, info in parsed.items():
            limit_raw = info.get("approval_limit_vnd", str(default_approval_limit_vnd))
            mapping[str(token)] = AuthenticatedActor(
                user_id=str(info["user_id"]),
                role=UserRole(str(info["role"])),
                approval_limit_vnd=Decimal(str(limit_raw)),
                can_force_reclaim=bool(info.get("can_force_reclaim", False)),
            )
        if not mapping and allow_dev_defaults:
            return dict(_DEFAULT_DEV_TOKENS)
        return mapping
