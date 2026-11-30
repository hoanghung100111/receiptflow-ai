"""DataOps manifest auditor enforcing split disjointness plus external API policy."""

import re
from collections.abc import Sequence
from dataclasses import dataclass

from receiptflow.domain.exceptions import DataOpsAuditError, DatasetPolicyViolationError
from receiptflow.domain.value_objects import ManifestRecord

_HEX64_RE = re.compile(r"^[0-9a-fA-F]{64}$")


@dataclass(frozen=True)
class DataOpsBounds:
    """Configurable DataOps manifest validation constraints."""

    min_manifest_records: int = 1
    require_unique_ids: bool = True
    require_group_split_disjoint: bool = True
    allowed_splits: tuple[str, ...] = ("dev", "val", "test", "workflow")
    enforce_external_api_gate: bool = True


@dataclass(frozen=True)
class DataOpsAuditReport:
    """Summary artifact emitted by DataQualityAuditor."""

    total_records: int
    split_counts: dict[str, int]
    source_counts: dict[str, int]
    external_api_blocked_count: int


class DataQualityAuditor:
    """Audits receipt dataset manifests against schema, leakage, license invariants."""

    def __init__(self, bounds: DataOpsBounds) -> None:
        self._bounds = bounds

    def enforce(self, records: Sequence[ManifestRecord]) -> DataOpsAuditReport:
        """Validate manifest invariants raising DataOpsAuditError on any violation."""
        if len(records) < self._bounds.min_manifest_records:
            raise DataOpsAuditError(
                f"Manifest count {len(records)} < minimum {self._bounds.min_manifest_records}"
            )

        seen_ids: set[str] = set()
        group_to_split: dict[str, str] = {}
        split_counts: dict[str, int] = {}
        source_counts: dict[str, int] = {}
        blocked_count = 0

        for rec in records:
            if not rec.document_id.strip():
                raise DataOpsAuditError("Encountered empty document_id in manifest")
            if self._bounds.require_unique_ids and rec.document_id in seen_ids:
                raise DataOpsAuditError(f"Duplicate document_id '{rec.document_id}'")
            seen_ids.add(rec.document_id)

            if rec.split not in self._bounds.allowed_splits:
                raise DataOpsAuditError(
                    f"Invalid split '{rec.split}' for document '{rec.document_id}'"
                )
            if not _HEX64_RE.match(rec.sha256):
                raise DataOpsAuditError(f"Invalid SHA-256 digest on document '{rec.document_id}'")

            if self._bounds.require_group_split_disjoint:
                prior_split = group_to_split.get(rec.group_id)
                if prior_split is not None and prior_split != rec.split:
                    raise DataOpsAuditError(
                        f"Group split leakage on group_id '{rec.group_id}': "
                        f"appears in '{prior_split}' plus '{rec.split}'"
                    )
                group_to_split[rec.group_id] = rec.split

            split_counts[rec.split] = split_counts.get(rec.split, 0) + 1
            source_counts[rec.dataset_source] = source_counts.get(rec.dataset_source, 0) + 1
            if not rec.allow_external_api:
                blocked_count += 1

        return DataOpsAuditReport(
            total_records=len(records),
            split_counts=split_counts,
            source_counts=source_counts,
            external_api_blocked_count=blocked_count,
        )

    def enforce_external_api_gate(self, records: Sequence[ManifestRecord]) -> None:
        """Block execution when any sample forbids external Cloud API transmission."""
        if not self._bounds.enforce_external_api_gate:
            return
        disallowed = [rec.document_id for rec in records if not rec.allow_external_api]
        if disallowed:
            sample_list = ", ".join(disallowed[:5])
            raise DatasetPolicyViolationError(
                f"External Cloud API blocked for {len(disallowed)} dataset samples: {sample_list}"
            )
