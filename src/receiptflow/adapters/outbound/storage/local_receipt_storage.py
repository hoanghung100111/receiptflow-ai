"""Filesystem receipt image adapter performing magic-byte validation plus geometry compression."""

import hashlib
import io
import re
from pathlib import Path

from PIL import Image, ImageFilter, ImageOps, ImageStat, UnidentifiedImageError

from receiptflow.domain.exceptions import ResourceNotFoundError, ValidationDomainError
from receiptflow.domain.value_objects import StoredReceiptImage

_SAFE_KEY_RE = re.compile(r"^[A-Za-z0-9_\-]+/[A-Za-z0-9_\-.]+$")


class LocalReceiptStorageAdapter:
    """Validates, resizes preserving aspect ratio, stores receipt images on disk."""

    def __init__(
        self,
        *,
        root_dir: Path,
        max_image_side_px: int = 1600,
        jpeg_quality: int = 88,
        max_upload_bytes: int = 10_485_760,
        allowed_mime_types: tuple[str, ...] = ("image/jpeg", "image/png", "image/webp"),
    ) -> None:
        self._root_dir = root_dir.resolve()
        self._max_side = max_image_side_px
        self._jpeg_quality = jpeg_quality
        self._max_bytes = max_upload_bytes
        self._allowed_mimes = frozenset(allowed_mime_types)

    def store_receipt(
        self,
        raw_bytes: bytes,
        declared_mime_type: str,
        *,
        case_code: str,
        version_number: int,
    ) -> StoredReceiptImage:
        """Inspect magic bytes, normalize orientation/resolution, persist JPEG."""
        if not raw_bytes:
            raise ValidationDomainError("Uploaded receipt image is empty")
        if len(raw_bytes) > self._max_bytes:
            raise ValidationDomainError(
                f"Receipt file size {len(raw_bytes)} exceeds limit {self._max_bytes}"
            )

        actual_mime = self._sniff_magic_mime(raw_bytes)
        if actual_mime is None or actual_mime not in self._allowed_mimes:
            raise ValidationDomainError(
                "Invalid image magic bytes; only JPEG, PNG, WEBP receipts are accepted"
            )

        raw_sha256 = hashlib.sha256(raw_bytes).hexdigest()
        try:
            with Image.open(io.BytesIO(raw_bytes)) as opened:
                transposed = ImageOps.exif_transpose(opened)
                rgb_img = transposed.convert("RGB")
        except (UnidentifiedImageError, OSError) as exc:
            raise ValidationDomainError("Corrupted receipt image stream") from exc

        sharpness = self._estimate_sharpness(rgb_img)
        dhash_hex = self._compute_dhash(rgb_img)

        width, height = rgb_img.size
        if max(width, height) > self._max_side:
            scale = self._max_side / float(max(width, height))
            target_size = (max(1, round(width * scale)), max(1, round(height * scale)))
            rgb_img = rgb_img.resize(target_size, Image.Resampling.LANCZOS)

        out_buf = io.BytesIO()
        rgb_img.save(out_buf, format="JPEG", quality=self._jpeg_quality, optimize=True)
        normalized_bytes = out_buf.getvalue()

        safe_case = re.sub(r"[^A-Za-z0-9_\-]", "", case_code) or "CASE"
        storage_key = f"{safe_case}/v{version_number}_{raw_sha256[:12]}.jpg"
        dest_path = (self._root_dir / storage_key).resolve()
        if not str(dest_path).startswith(str(self._root_dir)):
            raise ValidationDomainError("Path traversal blocked on storage key")

        dest_path.parent.mkdir(parents=True, exist_ok=True)
        dest_path.write_bytes(normalized_bytes)

        return StoredReceiptImage(
            storage_key=storage_key,
            mime_type="image/jpeg",
            file_size_bytes=len(normalized_bytes),
            image_sha256=raw_sha256,
            image_dhash=dhash_hex,
            sharpness_score=sharpness,
            normalized_bytes=normalized_bytes,
        )

    def read_receipt_bytes(self, storage_key: str) -> tuple[bytes, str]:
        """Read stored receipt bytes verifying safe relative storage key."""
        if not _SAFE_KEY_RE.match(storage_key):
            raise ValidationDomainError("Invalid storage_key format")
        target = (self._root_dir / storage_key).resolve()
        if not str(target).startswith(str(self._root_dir)) or not target.is_file():
            raise ResourceNotFoundError(f"Stored receipt '{storage_key}' not found")
        return target.read_bytes(), "image/jpeg"

    @staticmethod
    def _sniff_magic_mime(data: bytes) -> str | None:
        if data.startswith(b"\xff\xd8\xff"):
            return "image/jpeg"
        if data.startswith(b"\x89PNG\r\n\x1a\n"):
            return "image/png"
        if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
            return "image/webp"
        return None

    @staticmethod
    def _estimate_sharpness(image: Image.Image) -> float:
        gray = image.convert("L")
        edges = gray.filter(ImageFilter.FIND_EDGES)
        variance = ImageStat.Stat(edges).var[0]
        return round(float(variance), 2)

    @staticmethod
    def _compute_dhash(image: Image.Image) -> str:
        tiny = image.convert("L").resize((9, 8), Image.Resampling.BILINEAR)
        pixels = list(tiny.getdata())
        bits = 0
        for row in range(8):
            offset = row * 9
            for col in range(8):
                bits = (bits << 1) | (1 if pixels[offset + col] > pixels[offset + col + 1] else 0)
        return f"{bits:016x}"
