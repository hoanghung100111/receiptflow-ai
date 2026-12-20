"""Stateless S3/Cloudflare R2/MinIO ReceiptStoragePort adapter using SigV4 presigned HTTP."""

import re
from collections.abc import Sequence

import httpx

from receiptflow.adapters.outbound.storage.media_preprocessor import (
    PreparedReceiptMedia,
    ReceiptMediaPreprocessor,
)
from receiptflow.adapters.outbound.storage.s3_sigv4_storage import S3SigV4Presigner
from receiptflow.domain.exceptions import (
    ExternalDependencyError,
    ResourceNotFoundError,
    ValidationDomainError,
)
from receiptflow.domain.value_objects import StoredReceiptImage

_SAFE_KEY_RE = re.compile(r"^[A-Za-z0-9_\-]+/[A-Za-z0-9_\-.]+$")


class S3ReceiptStorageAdapter:
    """Stores normalized receipts in S3-compatible object storage for stateless multi-node scale."""

    def __init__(
        self,
        *,
        presigner: S3SigV4Presigner,
        max_image_side_px: int = 1600,
        max_image_pixels: int = 36_000_000,
        max_pdf_pages: int = 3,
        jpeg_quality: int = 88,
        max_upload_bytes: int = 10_485_760,
        allowed_mime_types: tuple[str, ...] = (
            "image/jpeg",
            "image/png",
            "image/webp",
            "image/heic",
            "image/heif",
            "application/pdf",
            "application/xml",
            "text/xml",
        ),
        http_client: httpx.Client | None = None,
    ) -> None:
        self._presigner = presigner
        self._client = http_client or httpx.Client(timeout=15.0)
        self._preprocessor = ReceiptMediaPreprocessor(
            max_image_side_px=max_image_side_px,
            max_image_pixels=max_image_pixels,
            max_pdf_pages=max_pdf_pages,
            jpeg_quality=jpeg_quality,
            max_upload_bytes=max_upload_bytes,
            allowed_mime_types=allowed_mime_types,
        )

    def store_receipt(
        self,
        raw_bytes: bytes,
        declared_mime_type: str,
        *,
        case_code: str,
        version_number: int,
    ) -> StoredReceiptImage:
        """Validate, preprocess, upload receipt payload to S3-compatible object storage."""
        _ = declared_mime_type
        prepared = self._preprocessor.prepare_single(raw_bytes)
        return self._upload_prepared(prepared, case_code=case_code, version_number=version_number)

    def store_multi_shot_receipt(
        self,
        frames: Sequence[bytes],
        *,
        case_code: str,
        version_number: int,
    ) -> StoredReceiptImage:
        """Stitch multiple receipt frames uploading combined tall JPEG to S3."""
        prepared = self._preprocessor.prepare_multi_shot(frames)
        return self._upload_prepared(prepared, case_code=case_code, version_number=version_number)

    def read_receipt_bytes(self, storage_key: str) -> tuple[bytes, str]:
        """Download receipt object bytes via SigV4 presigned GET URL."""
        if not _SAFE_KEY_RE.match(storage_key):
            raise ValidationDomainError("Invalid storage_key format")
        signed = self._presigner.presign_get(storage_key, expires_in_seconds=120)
        resp = self._client.get(signed.url)
        if resp.status_code == 404:
            raise ResourceNotFoundError(f"Stored receipt '{storage_key}' not found in S3")
        if resp.status_code >= 400:
            raise ExternalDependencyError(f"S3 GET failed with HTTP {resp.status_code}")
        mime = "application/xml" if storage_key.endswith(".xml") else "image/jpeg"
        return resp.content, mime

    def _upload_prepared(
        self,
        prepared: PreparedReceiptMedia,
        *,
        case_code: str,
        version_number: int,
    ) -> StoredReceiptImage:
        safe_case = re.sub(r"[^A-Za-z0-9_\-]", "_", case_code) or "CASE"
        storage_key = (
            f"{safe_case}/v{version_number}_{prepared.raw_sha256[:12]}.{prepared.extension}"
        )
        signed = self._presigner.presign_put(storage_key, expires_in_seconds=120)
        resp = self._client.put(
            signed.url,
            content=prepared.normalized_bytes,
            headers={"Content-Type": prepared.output_mime_type},
        )
        if resp.status_code >= 400:
            raise ExternalDependencyError(f"S3 PUT failed with HTTP {resp.status_code}")
        return StoredReceiptImage(
            storage_key=storage_key,
            mime_type=prepared.output_mime_type,
            file_size_bytes=len(prepared.normalized_bytes),
            image_sha256=prepared.raw_sha256,
            image_dhash=prepared.image_dhash,
            sharpness_score=prepared.sharpness_score,
            normalized_bytes=prepared.normalized_bytes,
            source_kind=prepared.source_kind,
            page_count=prepared.page_count,
        )
