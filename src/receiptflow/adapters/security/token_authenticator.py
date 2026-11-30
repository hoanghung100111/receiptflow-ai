"""Bearer token authenticator paired with constant-time HMAC-SHA256 webhook verification."""

import hashlib
import hmac
import json

from receiptflow.domain.enums import UserRole
from receiptflow.domain.exceptions import AuthenticationError
from receiptflow.domain.value_objects import AuthenticatedActor

_DEFAULT_DEV_TOKENS: dict[str, tuple[str, UserRole]] = {
    "dev-submitter-token": ("11111111-1111-1111-1111-111111111111", UserRole.SUBMITTER),
    "dev-reviewer-token": ("22222222-2222-2222-2222-222222222222", UserRole.REVIEWER),
}


class TokenHmacAuthenticatorAdapter:
    """Implements AuthenticatorPort for REST users plus inbound n8n webhooks."""

    def __init__(
        self,
        *,
        auth_enabled: bool = True,
        tokens_json: str = "{}",
        require_n8n_hmac: bool = True,
        n8n_webhook_secret: str | None = None,
        allow_dev_default_tokens: bool = False,
    ) -> None:
        self._auth_enabled = auth_enabled
        self._require_hmac = require_n8n_hmac
        self._hmac_secret = n8n_webhook_secret
        self._token_map = self._parse_tokens(tokens_json, allow_dev_default_tokens)

    def authenticate_bearer(self, authorization_header: str | None) -> AuthenticatedActor:
        """Verify Authorization: Bearer <token> returning AuthenticatedActor."""
        if not self._auth_enabled:
            return AuthenticatedActor(user_id="anonymous-dev", role=UserRole.REVIEWER)

        if not authorization_header or not authorization_header.startswith("Bearer "):
            raise AuthenticationError("Missing Bearer token in Authorization header")

        raw_token = authorization_header.removeprefix("Bearer ").strip()
        resolved = self._token_map.get(raw_token)
        if resolved is None:
            raise AuthenticationError("Invalid or expired Bearer token")

        user_id, role = resolved
        return AuthenticatedActor(user_id=user_id, role=role)

    def verify_webhook_signature(self, raw_body: bytes, signature_header: str | None) -> None:
        """Verify X-ReceiptFlow-Signature HMAC-SHA256 digest in constant time."""
        if not self._require_hmac:
            return
        if not self._hmac_secret:
            raise AuthenticationError("Webhook HMAC verification enabled without configured secret")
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
        tokens_json: str, allow_dev_defaults: bool
    ) -> dict[str, tuple[str, UserRole]]:
        parsed = json.loads(tokens_json) if tokens_json.strip() else {}
        mapping: dict[str, tuple[str, UserRole]] = {}
        for token, info in parsed.items():
            mapping[str(token)] = (str(info["user_id"]), UserRole(str(info["role"])))
        if not mapping and allow_dev_defaults:
            return dict(_DEFAULT_DEV_TOKENS)
        return mapping
