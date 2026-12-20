"""Enterprise OIDC/SSO authenticator validating JWT claims or UserInfo with group-to-role RBAC."""

import base64
import hashlib
import hmac
import json
import threading
import time
import uuid
from decimal import Decimal
from typing import Any

import httpx

from receiptflow.adapters.security.token_authenticator import TokenHmacAuthenticatorAdapter
from receiptflow.domain.enums import UserRole
from receiptflow.domain.exceptions import AuthenticationError
from receiptflow.domain.security_guardrails import validate_outbound_url
from receiptflow.domain.value_objects import AuthenticatedActor


def _b64url_decode(segment: str) -> bytes:
    padding = "=" * (-len(segment) % 4)
    return base64.urlsafe_b64decode(segment + padding)


def _deterministic_user_uuid(subject: str) -> str:
    try:
        return str(uuid.UUID(subject))
    except ValueError:
        return str(uuid.uuid5(uuid.NAMESPACE_URL, f"receiptflow:oidc:{subject}"))


class OidcCompositeAuthenticatorAdapter:
    """Authenticates OIDC/SSO Bearer tokens (HS256 JWT or UserInfo) with static fallback."""

    def __init__(
        self,
        *,
        fallback: TokenHmacAuthenticatorAdapter,
        oidc_enabled: bool = False,
        issuer: str = "",
        audience: str = "",
        userinfo_url: str = "",
        jwt_hs256_secret: str | None = None,
        admin_groups: tuple[str, ...] = ("receiptflow-admins",),
        reviewer_groups: tuple[str, ...] = ("receiptflow-finance",),
        default_role: UserRole = UserRole.SUBMITTER,
        default_approval_limit_vnd: Decimal = Decimal("500000000"),
        cache_ttl_seconds: float = 300.0,
        max_cache_entries: int = 2048,
        http_client: httpx.Client | None = None,
    ) -> None:
        self._fallback = fallback
        self._oidc_enabled = oidc_enabled
        self._issuer = issuer.rstrip("/")
        self._audience = audience
        self._userinfo_url = userinfo_url.strip()
        if self._userinfo_url:
            validate_outbound_url(self._userinfo_url, allow_private_network=True)
        self._hs256_secret = jwt_hs256_secret
        self._admin_groups = frozenset(g.casefold() for g in admin_groups)
        self._reviewer_groups = frozenset(g.casefold() for g in reviewer_groups)
        self._default_role = default_role
        self._default_limit = default_approval_limit_vnd
        self._cache_ttl = cache_ttl_seconds
        self._max_cache = max(64, max_cache_entries)
        self._cache_lock = threading.Lock()
        self._cache: dict[str, tuple[float, AuthenticatedActor]] = {}
        self._client = http_client or httpx.Client(timeout=5.0)

    def _put_cache(self, raw_token: str, expires_at: float, actor: AuthenticatedActor) -> None:
        with self._cache_lock:
            if len(self._cache) >= self._max_cache:
                now = time.monotonic()
                for k in [k for k, (exp, _) in self._cache.items() if exp <= now]:
                    del self._cache[k]
                if len(self._cache) >= self._max_cache:
                    for k in list(self._cache.keys())[: len(self._cache) // 2]:
                        del self._cache[k]
            self._cache[raw_token] = (expires_at, actor)

    def authenticate_bearer(self, authorization_header: str | None) -> AuthenticatedActor:
        """Verify OIDC JWT/UserInfo token when enabled, else delegate to static token map."""
        if not self._oidc_enabled:
            return self._fallback.authenticate_bearer(authorization_header)

        if not authorization_header or not authorization_header.startswith("Bearer "):
            raise AuthenticationError("Missing Bearer token in Authorization header")
        raw_token = authorization_header.removeprefix("Bearer ").strip()

        now = time.monotonic()
        with self._cache_lock:
            cached = self._cache.get(raw_token)
        if cached is not None and cached[0] > now:
            return cached[1]

        if raw_token.count(".") == 2 and self._hs256_secret:
            claims = self._verify_hs256_jwt(raw_token)
            actor = self._claims_to_actor(claims)
            self._put_cache(raw_token, now + self._cache_ttl, actor)
            return actor

        if self._userinfo_url:
            claims = self._fetch_userinfo(raw_token)
            actor = self._claims_to_actor(claims)
            self._put_cache(raw_token, now + self._cache_ttl, actor)
            return actor

        return self._fallback.authenticate_bearer(authorization_header)

    def verify_webhook_signature(
        self,
        raw_body: bytes,
        signature_header: str | None,
        *,
        timestamp_header: str | None = None,
        signature_v2_header: str | None = None,
    ) -> None:
        """Delegate inbound webhook HMAC verification to underlying authenticator."""
        self._fallback.verify_webhook_signature(
            raw_body,
            signature_header,
            timestamp_header=timestamp_header,
            signature_v2_header=signature_v2_header,
        )

    def _verify_hs256_jwt(self, token: str) -> dict[str, Any]:
        assert self._hs256_secret is not None
        header_b64, payload_b64, sig_b64 = token.split(".")
        try:
            header = json.loads(_b64url_decode(header_b64))
            payload = json.loads(_b64url_decode(payload_b64))
            provided_sig = _b64url_decode(sig_b64)
        except Exception as exc:
            raise AuthenticationError("Malformed JWT Bearer token") from exc

        if header.get("alg") != "HS256":
            raise AuthenticationError(f"Unsupported JWT alg '{header.get('alg')}'")

        signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
        expected_sig = hmac.new(
            self._hs256_secret.encode("utf-8"), signing_input, hashlib.sha256
        ).digest()
        if not hmac.compare_digest(expected_sig, provided_sig):
            raise AuthenticationError("Invalid JWT signature")

        now_ts = int(time.time())
        exp = payload.get("exp")
        if exp is not None and int(exp) < now_ts:
            raise AuthenticationError("JWT token has expired")
        nbf = payload.get("nbf")
        if nbf is not None and int(nbf) > now_ts:
            raise AuthenticationError("JWT token is not yet valid")
        if self._issuer and str(payload.get("iss", "")).rstrip("/") != self._issuer:
            raise AuthenticationError("JWT issuer mismatch")
        if self._audience:
            aud = payload.get("aud")
            aud_list = [aud] if isinstance(aud, str) else list(aud or [])
            if self._audience not in aud_list:
                raise AuthenticationError("JWT audience mismatch")
        return dict(payload)

    def _fetch_userinfo(self, raw_token: str) -> dict[str, Any]:
        try:
            resp = self._client.get(
                self._userinfo_url, headers={"Authorization": f"Bearer {raw_token}"}
            )
        except httpx.HTTPError as exc:
            raise AuthenticationError(f"OIDC UserInfo lookup failed: {exc}") from exc
        if resp.status_code != 200:
            raise AuthenticationError("Invalid or expired OIDC access token")
        return dict(resp.json())

    def _claims_to_actor(self, claims: dict[str, Any]) -> AuthenticatedActor:
        subject = str(claims.get("sub") or claims.get("email") or "").strip()
        if not subject:
            raise AuthenticationError("OIDC claims missing required 'sub' or 'email'")
        raw_groups = claims.get("groups") or claims.get("roles") or []
        if isinstance(raw_groups, str):
            raw_groups = [raw_groups]
        group_set = {str(g).casefold() for g in raw_groups}

        if group_set & self._admin_groups:
            role = UserRole.ADMIN
        elif group_set & self._reviewer_groups:
            role = UserRole.REVIEWER
        else:
            role = self._default_role

        return AuthenticatedActor(
            user_id=_deterministic_user_uuid(subject),
            role=role,
            approval_limit_vnd=self._default_limit,
            can_force_reclaim=(role == UserRole.ADMIN),
        )
