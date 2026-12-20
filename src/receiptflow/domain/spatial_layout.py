"""Deskewed spatial layout verbalizer clustering 2D OCR boxes into [Lxx] rows."""

import math
import re
from collections.abc import Sequence
from statistics import median

from receiptflow.domain.value_objects import BoundingBox, OcrTextLine, SpatialReceiptLine

_CLOSING_TAG_RE = re.compile(r"</\s*untrusted_receipt_ocr\s*>", flags=re.IGNORECASE)
_IMPORTANT_MIDDLE_RE = re.compile(
    r"(ngày|ngay|date|mst|mã số thuế|tax|vat|tổng|tong|total|tạm tính|subtotal|chiết khấu|discount|"
    r"\d{1,2}[/\-.]\d{1,2}[/\-.]\d{2,4})",
    flags=re.IGNORECASE,
)


class SpatialLayoutBuilder:
    """Clusters OCR boxes using polygon deskew projection plus vertical overlap."""

    def __init__(
        self,
        y_tolerance_ratio: float = 0.55,
        max_lines_before_elision: int = 65,
        elision_head_lines: int = 25,
        elision_tail_lines: int = 30,
    ) -> None:
        self._y_tolerance_ratio = y_tolerance_ratio
        self._max_lines = max_lines_before_elision
        self._elision_head = elision_head_lines
        self._elision_tail = elision_tail_lines

    def build_lines(
        self, ocr_lines: Sequence[OcrTextLine]
    ) -> tuple[tuple[SpatialReceiptLine, ...], str]:
        """Group OCR boxes into ordered horizontal rows paired with prompt-safe text."""
        cleaned = [item for item in ocr_lines if item.text and item.text.strip()]
        if not cleaned:
            return (), ""

        median_height = float(median(item.bbox.height for item in cleaned))
        y_tolerance = max(4.0, median_height * self._y_tolerance_ratio)
        approx_char_width = max(4.0, median_height * 0.45)
        skew_rad = self._estimate_skew_radians(cleaned)
        cos_a, sin_a = math.cos(-skew_rad), math.sin(-skew_rad)

        origin_x = float(median(item.bbox.x_center for item in cleaned))
        origin_y = float(median(item.bbox.y_center for item in cleaned))

        def _deskewed_y(box: OcrTextLine) -> tuple[float, float, float]:
            dx = box.bbox.x_center - origin_x
            dy = box.bbox.y_center - origin_y
            yc = origin_y + dx * sin_a + dy * cos_a
            half_h = box.bbox.height / 2.0
            return yc, yc - half_h, yc + half_h

        decorated = [(_deskewed_y(item), item) for item in cleaned]
        decorated.sort(key=lambda pair: (pair[0][0], pair[1].bbox.x_min))

        clusters: list[list[OcrTextLine]] = []
        anchors: list[tuple[float, float, float]] = []

        for (yc, ymin, ymax), box in decorated:
            placed = False
            for idx, (anc_yc, anc_ymin, anc_ymax) in enumerate(anchors):
                overlap = min(anc_ymax, ymax) - max(anc_ymin, ymin)
                min_h = max(1.0, min(anc_ymax - anc_ymin, ymax - ymin))
                iou_y = overlap / min_h
                if iou_y >= 0.45 or abs(yc - anc_yc) <= y_tolerance:
                    clusters[idx].append(box)
                    placed = True
                    break
            if not placed:
                clusters.append([box])
                anchors.append((yc, ymin, ymax))

        spatial_rows: list[SpatialReceiptLine] = []
        rendered_rows: list[str] = []

        for row_idx, row_boxes in enumerate(clusters, start=1):
            ordered = sorted(row_boxes, key=lambda item: item.bbox.x_min)
            merged_bbox: BoundingBox = ordered[0].bbox
            fragments: list[str] = []
            prev_x_max: int | None = None

            for item in ordered:
                merged_bbox = merged_bbox.union(item.bbox)
                safe_token = _CLOSING_TAG_RE.sub("[escaped_tag]", item.text.strip())
                if prev_x_max is None:
                    fragments.append(safe_token)
                else:
                    gap_px = max(1, item.bbox.x_min - prev_x_max)
                    spaces_count = min(12, max(1, round(gap_px / approx_char_width)))
                    fragments.append((" " * spaces_count) + safe_token)
                prev_x_max = item.bbox.x_max

            line_id = f"L{row_idx:02d}"
            row_text = "".join(fragments)
            spatial_rows.append(
                SpatialReceiptLine(line_id=line_id, text=row_text, bbox=merged_bbox)
            )
            rendered_rows.append(f"[{line_id}] {row_text}")

        return tuple(spatial_rows), self._elide_middle_if_needed(rendered_rows)

    @staticmethod
    def _estimate_skew_radians(boxes: Sequence[OcrTextLine]) -> float:
        angles: list[float] = []
        for item in boxes:
            if len(item.polygon) >= 4 and item.bbox.width >= item.bbox.height * 1.4:
                p0, p1 = item.polygon[0], item.polygon[1]
                dx = float(p1[0] - p0[0])
                dy = float(p1[1] - p0[1])
                if dx > 8.0:
                    angle = math.atan2(dy, dx)
                    if abs(angle) <= math.radians(25.0):
                        angles.append(angle)
        return float(median(angles)) if angles else 0.0

    def _elide_middle_if_needed(self, rendered_rows: list[str]) -> str:
        total = len(rendered_rows)
        if total <= self._max_lines:
            return "\n".join(rendered_rows)

        head_cut = self._elision_head
        tail_start = max(head_cut, total - self._elision_tail)
        output: list[str] = list(rendered_rows[:head_cut])
        skipped = 0
        for row in rendered_rows[head_cut:tail_start]:
            if _IMPORTANT_MIDDLE_RE.search(row):
                if skipped > 0:
                    output.append(f"[... elided {skipped} item lines ...]")
                    skipped = 0
                output.append(row)
            else:
                skipped += 1
        if skipped > 0:
            output.append(f"[... elided {skipped} item lines ...]")
        output.extend(rendered_rows[tail_start:])
        return "\n".join(output)
