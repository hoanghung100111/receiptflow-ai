"""Reviewer decision use case recording atomic ReviewDecision plus OutboxEvent."""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from receiptflow.domain.entities import ExtractionRun, OutboxEvent, ReviewDecision
from receiptflow.domain.enums import (
    DecisionType,
    OutboxEventType,
    OutboxStatus,
    UserRole,
)
from receiptflow.domain.exceptions import (
    AuthorizationError,
    ConflictDomainError,
    ResourceNotFoundError,
    ValidationDomainError,
)
from receiptflow.domain.telemetry_aggregator import TelemetryAggregator
from receiptflow.domain.value_objects import AuthenticatedActor
from receiptflow.ports.driving import ReviewDecisionInput
from receiptflow.ports.repositories import CaseAggregateSnapshot, CaseRepositoryPort


def _utc_now_iso() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


@dataclass(frozen=True)
class ReviewCommand:
    """Input payload submitted by a human REVIEWER."""

    expense_case_id: str
    submission_version_id: str
    decision_type: DecisionType
    seller: str | None = None
    seller_address: str | None = None
    timestamp: str | None = None
    total_cost: Decimal | int | None = None
    currency: str | None = None
    change_request_message: str | None = None


class ReviewReceiptUseCase:
    """Enforces REVIEWER role, records edits for drift telemetry, appends OutboxEvent."""

    def __init__(
        self,
        repo: CaseRepositoryPort,
        telemetry: TelemetryAggregator,
        max_outbox_attempts: int = 5,
    ) -> None:
        self._repo = repo
        self._telemetry = telemetry
        self._max_outbox_attempts = max_outbox_attempts

    def review_from_input(
        self, actor: AuthenticatedActor, payload: ReviewDecisionInput
    ) -> CaseAggregateSnapshot:
        """Adapt driving DTO into ReviewCommand delegating to submit_review."""
        return self.submit_review(
            actor=actor,
            command=ReviewCommand(
                expense_case_id=payload.expense_case_id,
                submission_version_id=payload.submission_version_id,
                decision_type=payload.decision_type,
                seller=payload.seller,
                seller_address=payload.seller_address,
                timestamp=payload.timestamp,
                total_cost=payload.total_cost,
                currency=payload.currency,
                change_request_message=payload.change_request_message,
            ),
        )

    def submit_review(
        self,
        *,
        actor: AuthenticatedActor,
        command: ReviewCommand,
    ) -> CaseAggregateSnapshot:
        """Validate reviewer action atomically persisting decision alongside outbox event."""
        if actor.role != UserRole.REVIEWER:
            raise AuthorizationError("Only actors with REVIEWER role may decide ExpenseCases")

        snapshot = self._repo.get_case_snapshot(command.expense_case_id)
        if snapshot is None:
            raise ResourceNotFoundError(f"ExpenseCase '{command.expense_case_id}' not found")

        latest_version = snapshot.versions[-1]
        if latest_version.submission_version_id != command.submission_version_id:
            raise ConflictDomainError(
                "Review decision must target the active latest SubmissionVersion"
            )
        if command.submission_version_id in snapshot.review_decisions:
            raise ConflictDomainError("This SubmissionVersion has already been reviewed")

        run = snapshot.extraction_runs.get(command.submission_version_id)
        final_seller = (
            command.seller
            if command.seller is not None
            else (run.seller_normalized if run else None)
        )
        final_addr = (
            command.seller_address
            if command.seller_address is not None
            else (run.seller_address_normalized if run else None)
        )
        final_ts = (
            command.timestamp
            if command.timestamp is not None
            else (run.timestamp_normalized if run else None)
        )
        raw_cost = (
            Decimal(str(command.total_cost))
            if command.total_cost is not None
            else (run.total_cost_normalized if run else None)
        )
        final_cost: Decimal | None = raw_cost
        final_currency = command.currency or (run.currency if run else "VND") or "VND"

        if command.decision_type == DecisionType.APPROVE:
            if not final_seller or not final_ts or final_cost is None:
                raise ValidationDomainError(
                    "Approved receipt must have seller, timestamp, total_cost populated"
                )
        else:
            if not command.change_request_message or not command.change_request_message.strip():
                raise ValidationDomainError(
                    "change_request_message is required when requesting additional receipt info"
                )

        edited_fields = self._detect_edited_fields(
            run, final_seller, final_addr, final_ts, final_cost
        )
        now_iso = _utc_now_iso()
        updated_case = snapshot.case.apply_review_decision(command.decision_type, now_iso)

        decision = ReviewDecision(
            review_decision_id=str(uuid.uuid4()),
            submission_version_id=command.submission_version_id,
            reviewer_user_id=actor.user_id,
            decision_type=command.decision_type,
            seller=final_seller,
            seller_address=final_addr,
            timestamp=final_ts,
            total_cost=final_cost,
            currency=final_currency,
            edited_fields=edited_fields,
            change_request_message=(
                command.change_request_message.strip() if command.change_request_message else None
            ),
            decided_at=now_iso,
        )

        event_type = (
            OutboxEventType.CASE_APPROVED_FOR_SYNC
            if command.decision_type == DecisionType.APPROVE
            else OutboxEventType.CHANGE_REQUEST_CONFIRMED
        )
        idem_prefix = (
            "sheets_sync" if command.decision_type == DecisionType.APPROVE else "change_request"
        )
        idempotency_key = (
            f"{idem_prefix}:{updated_case.expense_case_id}:v{latest_version.version_number}"
        )

        payload: dict[str, Any] = {
            "expense_case_id": updated_case.expense_case_id,
            "case_code": updated_case.case_code,
            "submission_version_id": latest_version.submission_version_id,
            "version_number": latest_version.version_number,
            "submitter_user_id": updated_case.submitter_user_id,
            "purpose": updated_case.purpose,
            "description": updated_case.description,
            "idempotency_key": idempotency_key,
            "decision_type": command.decision_type.value,
            "seller": final_seller,
            "seller_address": final_addr,
            "timestamp": final_ts,
            "total_cost": str(final_cost) if final_cost is not None else None,
            "currency": final_currency,
            "change_request_message": decision.change_request_message,
            "decided_at": now_iso,
        }

        outbox_event = OutboxEvent(
            outbox_event_id=str(uuid.uuid4()),
            event_type=event_type,
            expense_case_id=updated_case.expense_case_id,
            submission_version_id=latest_version.submission_version_id,
            idempotency_key=idempotency_key,
            payload=payload,
            event_status=OutboxStatus.PENDING,
            attempt_count=0,
            max_attempts=self._max_outbox_attempts,
            available_at=now_iso,
            locked_until=None,
            last_error=None,
            created_at=now_iso,
            dispatched_at=None,
        )

        self._repo.save_review_with_outbox(updated_case, decision, outbox_event)
        self._telemetry.record_review(human_edited=len(edited_fields) > 0)

        refreshed = self._repo.get_case_snapshot(updated_case.expense_case_id)
        assert refreshed is not None
        return refreshed

    @staticmethod
    def _detect_edited_fields(
        run: ExtractionRun | None,
        seller: str | None,
        seller_address: str | None,
        timestamp: str | None,
        total_cost: Decimal | None,
    ) -> tuple[str, ...]:
        if run is None:
            return ()
        edited: list[str] = []
        if seller != run.seller_normalized:
            edited.append("seller")
        if seller_address != run.seller_address_normalized:
            edited.append("seller_address")
        if timestamp != run.timestamp_normalized:
            edited.append("timestamp")
        if total_cost != run.total_cost_normalized:
            edited.append("total_cost")
        return tuple(edited)
