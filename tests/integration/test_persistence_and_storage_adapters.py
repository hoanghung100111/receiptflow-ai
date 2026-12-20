"""Integration tests for local receipt image storage plus governed manifest loader."""

import io
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from receiptflow.adapters.outbound.storage.jsonl_manifest_loader import JsonlDatasetManifestAdapter
from receiptflow.adapters.outbound.storage.local_receipt_storage import LocalReceiptStorageAdapter
from receiptflow.domain.exceptions import ValidationDomainError


def _make_jpeg_bytes(width: int = 800, height: int = 1800) -> bytes:
    img = Image.new("RGB", (width, height), color=(255, 255, 255))
    draw = ImageDraw.Draw(img)
    for y in range(60, height - 60, 80):
        draw.rectangle((40, y, width - 40, y + 18), fill=(20, 20, 20))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=92)
    return buf.getvalue()


def test_local_receipt_storage_validates_magic_bytes_and_resizes_long_side(tmp_path: Path) -> None:
    storage = LocalReceiptStorageAdapter(
        root_dir=tmp_path / "receipts",
        max_image_side_px=1200,
        jpeg_quality=85,
        max_upload_bytes=5_000_000,
        allowed_mime_types=("image/jpeg", "image/png", "image/webp"),
    )

    with pytest.raises(ValidationDomainError, match="magic bytes"):
        storage.store_receipt(
            b"not-an-image-payload",
            "image/jpeg",
            case_code="EXP-01",
            version_number=1,
        )

    raw_jpeg = _make_jpeg_bytes(900, 2400)
    stored = storage.store_receipt(
        raw_jpeg,
        "image/jpeg",
        case_code="EXP-01",
        version_number=1,
    )
    assert len(stored.image_sha256) == 64
    assert stored.sharpness_score > 0.0

    persisted_bytes, mime = storage.read_receipt_bytes(stored.storage_key)
    assert mime == "image/jpeg"
    with Image.open(io.BytesIO(persisted_bytes)) as reloaded:
        assert max(reloaded.size) <= 1200


def test_jsonl_manifest_loader_reads_governed_manifest() -> None:
    repo_root = Path(__file__).resolve().parents[2]
    loader = JsonlDatasetManifestAdapter(
        manifest_path=repo_root / "data" / "manifests" / "mc_ocr_manifest.jsonl",
        dataset_root=repo_root / "data",
    )
    records, digest = loader.load_manifest()
    assert len(records) == 6
    assert len(digest) == 64
    img_bytes, mime = loader.read_sample_image(records[0])
    assert len(img_bytes) > 100
    assert mime == "image/jpeg"
