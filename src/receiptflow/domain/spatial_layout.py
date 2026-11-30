"""Spatial layout verbalizer reconstructing 2D OCR boxes into tagged horizontal rows."""

from collections.abc import Sequence
from statistics import median

from receiptflow.domain.value_objects import BoundingBox, OcrTextLine, SpatialReceiptLine


class SpatialLayoutBuilder:
    """Clusters OCR boxes sharing vertical centers into LATIN-style [Lxx] lines."""

    def __init__(self, y_tolerance_ratio: float = 0.55) -> None:
        self._y_tolerance_ratio = y_tolerance_ratio

    def build_lines(
        self, ocr_lines: Sequence[OcrTextLine]
    ) -> tuple[tuple[SpatialReceiptLine, ...], str]:
        """Group OCR boxes into ordered horizontal rows paired with formatted text."""
        cleaned = [item for item in ocr_lines if item.text and item.text.strip()]
        if not cleaned:
            return (), ""

        median_height = float(median(item.bbox.height for item in cleaned))
        y_tolerance = max(4.0, median_height * self._y_tolerance_ratio)
        approx_char_width = max(4.0, median_height * 0.45)

        sorted_by_y = sorted(cleaned, key=lambda item: (item.bbox.y_center, item.bbox.x_min))
        clusters: list[list[OcrTextLine]] = []
        cluster_centers: list[float] = []

        for box in sorted_by_y:
            placed = False
            for idx, center_y in enumerate(cluster_centers):
                if abs(box.bbox.y_center - center_y) <= y_tolerance:
                    clusters[idx].append(box)
                    cluster_centers[idx] = sum(x.bbox.y_center for x in clusters[idx]) / len(
                        clusters[idx]
                    )
                    placed = True
                    break
            if not placed:
                clusters.append([box])
                cluster_centers.append(box.bbox.y_center)

        spatial_rows: list[SpatialReceiptLine] = []
        rendered_rows: list[str] = []

        for row_idx, row_boxes in enumerate(clusters, start=1):
            ordered = sorted(row_boxes, key=lambda item: item.bbox.x_min)
            merged_bbox: BoundingBox = ordered[0].bbox
            fragments: list[str] = []
            prev_x_max: int | None = None

            for item in ordered:
                merged_bbox = merged_bbox.union(item.bbox)
                token = item.text.strip()
                if prev_x_max is None:
                    fragments.append(token)
                else:
                    gap_px = max(1, item.bbox.x_min - prev_x_max)
                    spaces_count = min(12, max(1, round(gap_px / approx_char_width)))
                    fragments.append((" " * spaces_count) + token)
                prev_x_max = item.bbox.x_max

            line_id = f"L{row_idx:02d}"
            row_text = "".join(fragments)
            spatial_rows.append(
                SpatialReceiptLine(line_id=line_id, text=row_text, bbox=merged_bbox)
            )
            rendered_rows.append(f"[{line_id}] {row_text}")

        return tuple(spatial_rows), "\n".join(rendered_rows)
