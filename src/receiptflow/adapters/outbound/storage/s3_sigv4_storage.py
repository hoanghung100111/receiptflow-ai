"""Lightweight AWS SigV4 presigned URL signer for Cloudflare R2, S3, Garage, MinIO."""

import hashlib
import hmac
from dataclasses import dataclass
from datetime import UTC, datetime
from urllib.parse import quote, urlencode, urlparse


@dataclass(frozen=True)
class PresignedUrlResult:
    """Short-lived S3-compatible presigned URL for zero-RAM direct browser transfer."""

    url: str
    method: str
    storage_key: str
    expires_in_seconds: int


class S3SigV4Presigner:
    """Computes standard AWS Signature Version 4 presigned PUT or GET URLs using stdlib."""

    def __init__(
        self,
        *,
        endpoint_url: str,
        bucket: str,
        access_key_id: str,
        secret_access_key: str,
        region: str = "auto",
    ) -> None:
        self._endpoint = endpoint_url.rstrip("/")
        self._bucket = bucket.strip("/")
        self._access_key = access_key_id
        self._secret_key = secret_access_key
        self._region = region

    def presign_put(
        self,
        storage_key: str,
        *,
        expires_in_seconds: int = 300,
        now_utc: datetime | None = None,
    ) -> PresignedUrlResult:
        """Generate a short-lived SigV4 presigned PUT URL for direct receipt upload."""
        url = self._sign("PUT", storage_key, expires_in_seconds, now_utc or datetime.now(UTC))
        return PresignedUrlResult(
            url=url,
            method="PUT",
            storage_key=storage_key,
            expires_in_seconds=expires_in_seconds,
        )

    def presign_get(
        self,
        storage_key: str,
        *,
        expires_in_seconds: int = 900,
        now_utc: datetime | None = None,
    ) -> PresignedUrlResult:
        """Generate a short-lived SigV4 presigned GET URL for direct browser image viewing."""
        url = self._sign("GET", storage_key, expires_in_seconds, now_utc or datetime.now(UTC))
        return PresignedUrlResult(
            url=url,
            method="GET",
            storage_key=storage_key,
            expires_in_seconds=expires_in_seconds,
        )

    def _sign(self, method: str, key: str, expires: int, now_dt: datetime) -> str:
        parsed = urlparse(self._endpoint)
        host = parsed.netloc
        amz_date = now_dt.strftime("%Y%m%dT%H%M%SZ")
        date_stamp = now_dt.strftime("%Y%m%d")
        credential_scope = f"{date_stamp}/{self._region}/s3/aws4_request"

        clean_key = key.lstrip("/")
        canonical_uri = f"/{quote(self._bucket, safe='')}/{quote(clean_key, safe='/')}"
        query_params = {
            "X-Amz-Algorithm": "AWS4-HMAC-SHA256",
            "X-Amz-Credential": f"{self._access_key}/{credential_scope}",
            "X-Amz-Date": amz_date,
            "X-Amz-Expires": str(max(1, min(604800, expires))),
            "X-Amz-SignedHeaders": "host",
        }
        canonical_query = urlencode(sorted(query_params.items()), quote_via=quote)
        canonical_headers = f"host:{host}\n"
        canonical_request = "\n".join(
            [method, canonical_uri, canonical_query, canonical_headers, "host", "UNSIGNED-PAYLOAD"]
        )
        string_to_sign = "\n".join(
            [
                "AWS4-HMAC-SHA256",
                amz_date,
                credential_scope,
                hashlib.sha256(canonical_request.encode("utf-8")).hexdigest(),
            ]
        )
        signing_key = self._derive_signing_key(date_stamp)
        signature = hmac.new(
            signing_key, string_to_sign.encode("utf-8"), hashlib.sha256
        ).hexdigest()
        return f"{self._endpoint}{canonical_uri}?{canonical_query}&X-Amz-Signature={signature}"

    def _derive_signing_key(self, date_stamp: str) -> bytes:
        k_date = hmac.new(
            f"AWS4{self._secret_key}".encode(), date_stamp.encode("utf-8"), hashlib.sha256
        ).digest()
        k_region = hmac.new(k_date, self._region.encode("utf-8"), hashlib.sha256).digest()
        k_service = hmac.new(k_region, b"s3", hashlib.sha256).digest()
        return hmac.new(k_service, b"aws4_request", hashlib.sha256).digest()
