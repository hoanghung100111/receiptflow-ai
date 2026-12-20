"""Pydantic HTTP request/response schemas plus domain snapshot serializers."""

from dataclasses import asdict
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from receiptflow.domain.entities import ExpenseCase, ExpenseReport
from receiptflow.domain.enums import DecisionType
from receiptflow.ports.repositories import CaseAggregateSnapshot


class ReviewDecisionRequest(BaseModel):
    """HTTP request payload submitted by a REVIEWER."""

    model_config = ConfigDict(extra="forbid")
    submission_version_id: str = Field(min_length=1)
    decision_type: DecisionType
    seller: str | None = None
    seller_address: str | None = None
    timestamp: str | None = None
    total_cost: Decimal | None = Field(default=None, ge=Decimal("0"))
    currency: str | None = None
    change_request_message: str | None = None


class CreateExpenseReportRequest(BaseModel):
    """HTTP payload creating an ExpenseReport trip envelope."""

    model_config = ConfigDict(extra="forbid")
    title: str = Field(min_length=1, max_length=255)
    advance_amount_vnd: Decimal = Field(default=Decimal("0"), ge=Decimal("0"))


class PresignUploadRequest(BaseModel):
    """HTTP payload requesting a short-lived S3/R2 SigV4 PUT URL."""

    model_config = ConfigDict(extra="forbid")
    filename: str = Field(min_length=1, max_length=200)
    content_type: str = Field(min_length=3, max_length=64)
    file_size_bytes: int = Field(ge=1, le=10_485_760)


class N8nSyncCallbackRequest(BaseModel):
    """Inbound callback payload posted by optional n8n Google Sheets workflow."""

    model_config = ConfigDict(extra="forbid")
    expense_case_id: str = Field(min_length=1)
    submission_version_id: str = Field(min_length=1)
    idempotency_key: str = Field(min_length=1)
    succeeded: bool
    external_row_ref: str | None = None
    n8n_execution_id: str | None = None
    error_detail: str | None = None


def _jsonify(obj: Any) -> Any:
    if isinstance(obj, Decimal):
        return int(obj) if obj == obj.to_integral_value() else float(obj)
    if isinstance(obj, dict):
        return {k: _jsonify(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_jsonify(item) for item in obj]
    return obj


def serialize_case_summary(case: ExpenseCase) -> dict[str, Any]:
    """Convert ExpenseCase entity into JSON-serializable dictionary."""
    return dict(_jsonify(asdict(case)))


def serialize_report(report: ExpenseReport) -> dict[str, Any]:
    """Convert ExpenseReport entity into JSON-serializable dictionary."""
    return dict(_jsonify(asdict(report)))


def serialize_case_snapshot(snapshot: CaseAggregateSnapshot) -> dict[str, Any]:
    """Convert CaseAggregateSnapshot into structured API response JSON."""
    raw = {
        "case": asdict(snapshot.case),
        "versions": [asdict(v) for v in snapshot.versions],
        "extraction_runs": {vid: asdict(r) for vid, r in snapshot.extraction_runs.items()},
        "review_decisions": {vid: asdict(d) for vid, d in snapshot.review_decisions.items()},
        "sync_records": [asdict(s) for s in snapshot.sync_records],
    }
    return dict(_jsonify(raw))
