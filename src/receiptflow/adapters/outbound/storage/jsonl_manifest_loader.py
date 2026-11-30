"""JSONL dataset manifest adapter loading MC-OCR, SROIE, CORD ground truth."""

import hashlib
import io
import json
from decimal import Decimal
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw

from receiptflow.domain.exceptions import DataOpsAuditError
from receiptflow.domain.value_objects import (
    BoundingBox,
    ManifestFieldGroundTruth,
    ManifestRecord,
    OcrTextLine,
)


class JsonlDatasetManifestAdapter:
    """Loads governed receipt benchmark manifests alongside sample image files."""

    def __init__(self, manifest_path: Path, dataset_root: Path) -> None:
        self._manifest_path = manifest_path.resolve()
        self._dataset_root = dataset_root.resolve()

    @property
    def dataset_root(self) -> Path:
        """Return resolved root directory of dataset assets."""
        return self._dataset_root

    def load_manifest(self) -> tuple[tuple[ManifestRecord, ...], str]:
        """Parse JSONL manifest entries returning records paired with SHA-256 digest."""
        if not self._manifest_path.is_file():
            raise DataOpsAuditError(f"Manifest file not found: {self._manifest_path}")

        raw_bytes = self._manifest_path.read_bytes()
        digest = hashlib.sha256(raw_bytes).hexdigest()
        records: list[ManifestRecord] = []

        for line_no, line in enumerate(raw_bytes.decode("utf-8").splitlines(), start=1):
            stripped = line.strip()
            if not stripped:
                continue
            try:
                obj = json.loads(stripped)
            except json.JSONDecodeError as exc:
                raise DataOpsAuditError(f"Invalid JSON on manifest line {line_no}") from exc
            records.append(self._parse_record(obj))

        return tuple(records), digest

    def read_sample_image(self, record: ManifestRecord) -> tuple[bytes, str]:
        """Read sample receipt image from disk or synthesize deterministic test card."""
        candidate = (self._dataset_root / record.image_rel_path).resolve()
        if str(candidate).startswith(str(self._dataset_root)) and candidate.is_file():
            ext = candidate.suffix.lower()
            mime = "image/png" if ext == ".png" else "image/jpeg"
            return candidate.read_bytes(), mime
        return self._render_synthetic_card(record), "image/jpeg"

    @staticmethod
    def _parse_field(raw: dict[str, Any]) -> ManifestFieldGroundTruth:
        norm = raw.get("normalized_value")
        return ManifestFieldGroundTruth(
            document_value=raw.get("document_value"),
            normalized_value=str(norm) if norm is not None else None,
            present=bool(raw.get("present", False)),
            readable=bool(raw.get("readable", False)),
        )

    def _parse_record(self, obj: dict[str, Any]) -> ManifestRecord:
        total_obj = dict(obj.get("total_cost") or {})
        raw_norm = total_obj.get("normalized_value")
        oracle_raw = obj.get("oracle_ocr_lines") or []
        oracle_lines: list[OcrTextLine] = []
        for item in oracle_raw:
            b = item.get("bbox") or [0, 0, 100, 20]
            oracle_lines.append(
                OcrTextLine(
                    text=str(item["text"]),
                    bbox=BoundingBox(int(b[0]), int(b[1]), int(b[2]), int(b[3])),
                )
            )
        return ManifestRecord(
            document_id=str(obj["document_id"]),
            dataset_source=str(obj["dataset_source"]),
            split=str(obj["split"]),
            group_id=str(obj["group_id"]),
            image_rel_path=str(obj["image_rel_path"]),
            sha256=str(obj["sha256"]),
            allow_external_api=bool(obj.get("allow_external_api", False)),
            allow_demo_display=bool(obj.get("allow_demo_display", False)),
            seller=self._parse_field(dict(obj["seller"])),
            seller_address=self._parse_field(dict(obj["seller_address"])),
            timestamp=self._parse_field(dict(obj["timestamp"])),
            total_cost_amount=Decimal(str(raw_norm)) if raw_norm is not None else None,
            total_cost_present=bool(total_obj.get("present", False)),
            total_cost_readable=bool(total_obj.get("readable", False)),
            currency=obj.get("currency"),
            oracle_ocr_lines=tuple(oracle_lines),
        )

    @staticmethod
    def _render_synthetic_card(record: ManifestRecord) -> bytes:
        canvas = Image.new("RGB", (520, 720), color=(252, 252, 250))
        draw = ImageDraw.Draw(canvas)
        lines = [
            record.seller.document_value or "",
            record.seller_address.document_value or "",
            record.timestamp.document_value or "",
            f"Tong cong: {record.total_cost_amount or ''}",
        ]
        y_pos = 40
        for row in lines:
            if row:
                draw.text(
                    (32, y_pos), row.encode("ascii", "ignore").decode("ascii"), fill=(0, 0, 0)
                )
                y_pos += 48
        buf = io.BytesIO()
        canvas.save(buf, format="JPEG", quality=85)
        return buf.getvalue()
