"""Immutable value objects representing receipt geometry, lexicons, ground truth."""

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from receiptflow.domain.enums import RiskFlag, UserRole


@dataclass(frozen=True)
class AuthenticatedActor:
    """Verified caller identity carrying role for server-side authorization."""

    user_id: str
    role: UserRole


@dataclass(frozen=True)
class BoundingBox:
    """Axis-aligned 2D rectangle enclosing an OCR text region."""

    x_min: int
    y_min: int
    x_max: int
    y_max: int

    @property
    def y_center(self) -> float:
        """Return vertical midpoint coordinate."""
        return (self.y_min + self.y_max) / 2.0

    @property
    def height(self) -> int:
        """Return non-negative pixel height."""
        return max(1, self.y_max - self.y_min)

    def union(self, other: "BoundingBox") -> "BoundingBox":
        """Merge two bounding boxes into their smallest enclosing rectangle."""
        return BoundingBox(
            x_min=min(self.x_min, other.x_min),
            y_min=min(self.y_min, other.y_min),
            x_max=max(self.x_max, other.x_max),
            y_max=max(self.y_max, other.y_max),
        )

    def to_dict(self) -> dict[str, int]:
        """Serialize rectangle coordinates for JSON persistence."""
        return {
            "x_min": self.x_min,
            "y_min": self.y_min,
            "x_max": self.x_max,
            "y_max": self.y_max,
        }


@dataclass(frozen=True)
class OcrTextLine:
    """Single detected text box returned by an OCR engine."""

    text: str
    bbox: BoundingBox
    confidence: float = 1.0


@dataclass(frozen=True)
class SpatialReceiptLine:
    """Horizontally reconstructed receipt row tagged with a stable line identifier."""

    line_id: str
    text: str
    bbox: BoundingBox


@dataclass(frozen=True)
class StoredReceiptImage:
    """Validated receipt image metadata produced upon storage ingestion."""

    storage_key: str
    mime_type: str
    file_size_bytes: int
    image_sha256: str
    image_dhash: str
    sharpness_score: float
    normalized_bytes: bytes


@dataclass(frozen=True)
class NormalizationLexicon:
    """Externalized Vietnamese receipt keywords injected from configuration."""

    currency_aliases: dict[str, str]
    shorthand_thousand_suffixes: tuple[str, ...]
    total_line_keywords: tuple[str, ...]
    subtotal_keywords: tuple[str, ...]
    discount_keywords: tuple[str, ...]
    tax_keywords: tuple[str, ...]
    non_total_cash_keywords: tuple[str, ...]
    seller_prefix_stopwords: tuple[str, ...]


@dataclass(frozen=True)
class NormalizedAmountResult:
    """Result of parsing a raw multi-currency monetary string into exact Decimal."""

    raw_text: str | None
    amount: Decimal | None
    currency: str | None


@dataclass(frozen=True)
class VerificationSummary:
    """Cross-field receipt validation output containing risk flags."""

    risk_flags: tuple[RiskFlag, ...]
    candidate_amounts: tuple[Decimal, ...]


@dataclass(frozen=True)
class RawStructuredExtraction:
    """Unnormalized structured fields returned by an LLM or VLM."""

    seller_raw: str | None
    seller_address_raw: str | None
    timestamp_raw: str | None
    total_cost_raw: str | None
    currency_raw: str | None
    seller_line_ids: tuple[str, ...] = ()
    seller_address_line_ids: tuple[str, ...] = ()
    timestamp_line_ids: tuple[str, ...] = ()
    total_cost_line_ids: tuple[str, ...] = ()


@dataclass(frozen=True)
class PipelineExecutionOutput:
    """Complete execution result emitted by an AI extraction pipeline."""

    pipeline_code: str
    ocr_model_version: str
    llm_model_version: str
    ocr_lines: tuple[OcrTextLine, ...]
    spatial_lines: tuple[SpatialReceiptLine, ...]
    spatial_text: str
    raw_extraction: RawStructuredExtraction
    ocr_latency_ms: float
    llm_latency_ms: float
    total_latency_ms: float
    estimated_cost_usd: float

    def build_evidence_map(self) -> dict[str, list[dict[str, Any]]]:
        """Map extracted fields to matching spatial line text plus coordinates."""
        lookup = {line.line_id: line for line in self.spatial_lines}
        mapping = {
            "seller": self.raw_extraction.seller_line_ids,
            "seller_address": self.raw_extraction.seller_address_line_ids,
            "timestamp": self.raw_extraction.timestamp_line_ids,
            "total_cost": self.raw_extraction.total_cost_line_ids,
        }
        evidence: dict[str, list[dict[str, Any]]] = {}
        for field_name, ids in mapping.items():
            matched: list[dict[str, Any]] = []
            for lid in ids:
                if lid in lookup:
                    row = lookup[lid]
                    matched.append(
                        {"line_id": row.line_id, "text": row.text, "bbox": row.bbox.to_dict()}
                    )
            evidence[field_name] = matched
        return evidence


@dataclass(frozen=True)
class ManifestFieldGroundTruth:
    """Ground-truth annotation for a single string field in benchmark datasets."""

    document_value: str | None
    normalized_value: str | None
    present: bool
    readable: bool


@dataclass(frozen=True)
class ManifestRecord:
    """Dataset manifest entry carrying provenance, split group, license flags."""

    document_id: str
    dataset_source: str
    split: str
    group_id: str
    image_rel_path: str
    sha256: str
    allow_external_api: bool
    allow_demo_display: bool
    seller: ManifestFieldGroundTruth
    seller_address: ManifestFieldGroundTruth
    timestamp: ManifestFieldGroundTruth
    total_cost_amount: Decimal | None
    total_cost_present: bool
    total_cost_readable: bool
    currency: str | None
    oracle_ocr_lines: tuple[OcrTextLine, ...] = ()
