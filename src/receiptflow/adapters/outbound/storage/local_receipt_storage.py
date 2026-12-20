"""Filesystem receipt storage adapter delegating media normalization to ReceiptMediaPreprocessor."""

import re
from collections.abc import Sequence
from pathlib import Path

from receiptflow.adapters.outbound.storage.media_preprocessor import (
    PreparedReceiptMedia,
    ReceiptMediaPreprocessor,
)
from receiptflow.domain.exceptions import ResourceNotFoundError, ValidationDomainError
from receiptflow.domain.value_objects import StoredReceiptImage

_SAFE_KEY_RE = re.compile(r"^[A-Za-z0-9_\-]+/[A-Za-z0-9_\-.]+$")


class LocalReceiptStorageAdapter:
    """Validates, normalizes, persists receipt images, PDFs, HEICs, or XMLs on disk."""

    def __init__(
        self,
        *,
        root_dir: Path,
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
    ) -> None:
        self._root_dir = root_dir.resolve()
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
        """Inspect magic bytes, normalize geometry or XML, persist media on disk."""
        _ = declared_mime_type
        prepared = self._preprocessor.prepare_single(raw_bytes)
        return self._persist_prepared(prepared, case_code=case_code, version_number=version_number)

    def store_multi_shot_receipt(
        self,
        frames: Sequence[bytes],
        *,
        case_code: str,
        version_number: int,
    ) -> StoredReceiptImage:
        """Stitch multiple sequential receipt frames persisting combined tall JPEG."""
        prepared = self._preprocessor.prepare_multi_shot(frames)
        return self._persist_prepared(prepared, case_code=case_code, version_number=version_number)

    def read_receipt_bytes(self, storage_key: str) -> tuple[bytes, str]:
        """Read stored receipt bytes verifying safe relative storage key."""
        if not _SAFE_KEY_RE.match(storage_key):
            raise ValidationDomainError("Invalid storage_key format")
        target = (self._root_dir / storage_key).resolve()
        if not str(target).startswith(str(self._root_dir)) or not target.is_file():
            raise ResourceNotFoundError(f"Stored receipt '{storage_key}' not found")
        mime = "application/xml" if storage_key.endswith(".xml") else "image/jpeg"
        return target.read_bytes(), mime

    def build_download_url(self, expense_case_id: str, version_number: int) -> str:
        """Return canonical relative API media download path."""
        return f"/v1/cases/{expense_case_id}/versions/{version_number}/image"

    def _persist_prepared(
        self,
        prepared: PreparedReceiptMedia,
        *,
        case_code: str,
        version_number: int,
    ) -> StoredReceiptImage:
        safe_case = re.sub(r"[^A-Za-z0-9_\-]", "", case_code) or "CASE"
        storage_key = (
            f"{safe_case}/v{version_number}_{prepared.raw_sha256[:12]}.{prepared.extension}"
        )
        dest_path = (self._root_dir / storage_key).resolve()
        if not str(dest_path).startswith(str(self._root_dir)):
            raise ValidationDomainError("Path traversal blocked on storage key")

        dest_path.parent.mkdir(parents=True, exist_ok=True)
        dest_path.write_bytes(prepared.normalized_bytes)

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
