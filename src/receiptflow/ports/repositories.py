"""Aggregate read-model snapshot shared across Hexagonal persistence ports."""

from dataclasses import dataclass

from receiptflow.domain.entities import (
    ExpenseCase,
    ExtractionRun,
    ReviewDecision,
    SubmissionVersion,
    SyncRecord,
)


@dataclass(frozen=True)
class CaseAggregateSnapshot:
    """Read-model projection bundling an ExpenseCase with its full version history."""

    case: ExpenseCase
    versions: tuple[SubmissionVersion, ...]
    extraction_runs: dict[str, ExtractionRun]
    review_decisions: dict[str, ReviewDecision]
    sync_records: tuple[SyncRecord, ...]
