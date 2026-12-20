"""Inbound driving DTO carrying reviewer decision fields across Hexagonal boundary."""

from dataclasses import dataclass
from decimal import Decimal

from receiptflow.domain.enums import DecisionType


@dataclass(frozen=True)
class ReviewDecisionInput:
    """Inbound DTO carrying reviewer decision fields across driving boundary."""

    expense_case_id: str
    submission_version_id: str
    decision_type: DecisionType
    seller: str | None = None
    seller_address: str | None = None
    timestamp: str | None = None
    total_cost: Decimal | None = None
    currency: str | None = None
    change_request_message: str | None = None
