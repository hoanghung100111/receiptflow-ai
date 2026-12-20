"""Asynchronous reviewer decision use case enforcing four-eyes, soft-lock, approval limits."""

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from receiptflow.domain.entities import (
    AuditEvent,
    ExtractionRun,
    OutboxEvent,
    ReviewDecision,
)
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
from receiptflow.domain.identifiers import generate_uuid7
from receiptflow.domain.normalization import ReceiptFieldNormalizer
from receiptflow.domain.value_objects import AuthenticatedActor
from receiptflow.ports.async_repositories import AsyncCaseRepositoryPort
from receiptflow.ports.driving import ReviewDecisionInput
from receiptflow.ports.ledger import AsyncLedgerPosterPort
from receiptflow.ports.repositories import CaseAggregateSnapshot
from receiptflow.ports.telemetry import TelemetryPort


def _utc_now_iso() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


class AsyncReviewReceiptUseCase:
    """Enforces REVIEWER authority, four-eyes anti-self-approval, soft-lock, atomic outbox."""

    def __init__(
        self,
        repo: AsyncCaseRepositoryPort,
        normalizer: ReceiptFieldNormalizer,
        *,
        telemetry: TelemetryPort | None = None,
        ledger_poster: AsyncLedgerPosterPort | None = None,
        max_outbox_attempts: int = 5,
    ) -> None:
        self._repo = repo
        self._normalizer = normalizer
        self._telemetry = telemetry
        self._ledger_poster = ledger_poster
        self._max_outbox_attempts = max_outbox_attempts

    async def submit_review(
        self, actor: AuthenticatedActor, payload: ReviewDecisionInput
    ) -> CaseAggregateSnapshot:
        """Validate reviewer authority atomically persisting decision, audit, outbox."""
        if actor.role not in (UserRole.REVIEWER, UserRole.ADMIN):
            raise AuthorizationError("Only REVIEWER or ADMIN actors may decide ExpenseCases")

        snapshot = await self._repo.get_case_snapshot(payload.expense_case_id)
        if snapshot is None:
            raise ResourceNotFoundError(f"ExpenseCase '{payload.expense_case_id}' not found")

        if snapshot.case.submitter_user_id == actor.user_id:
            raise AuthorizationError("Four-eyes policy forbids self-approving own ExpenseCase")

        now_iso = _utc_now_iso()
        foreign_claim_active = (
            snapshot.case.claimed_by_user_id is not None
            and snapshot.case.claimed_by_user_id != actor.user_id
            and snapshot.case.claim_expires_at is not None
            and snapshot.case.claim_expires_at > now_iso
        )
        if foreign_claim_active and not actor.can_force_reclaim:
            raise ConflictDomainError(
                f"ExpenseCase is actively claimed by reviewer '{snapshot.case.claimed_by_user_id}'"
            )

        latest_version = snapshot.versions[-1]
        if latest_version.submission_version_id != payload.submission_version_id:
            raise ConflictDomainError("Review must target the active latest SubmissionVersion")
        if payload.submission_version_id in snapshot.review_decisions:
            raise ConflictDomainError("This SubmissionVersion has already been reviewed")

        run = snapshot.extraction_runs.get(payload.submission_version_id)
        final_seller = (
            payload.seller
            if payload.seller is not None
            else (run.seller_normalized if run else None)
        )
        final_addr = (
            payload.seller_address
            if payload.seller_address is not None
            else (run.seller_address_normalized if run else None)
        )
        final_ts = (
            payload.timestamp
            if payload.timestamp is not None
            else (run.timestamp_normalized if run else None)
        )
        final_cost = (
            Decimal(str(payload.total_cost))
            if payload.total_cost is not None
            else (run.total_cost_normalized if run else None)
        )
        final_currency = payload.currency or (run.currency if run else "VND") or "VND"
        fx_rate, base_vnd = self._normalizer.compute_base_vnd(final_cost, final_currency)

        if payload.decision_type == DecisionType.APPROVE:
            if not final_seller or not final_ts or final_cost is None:
                raise ValidationDomainError(
                    "Approved receipt must have seller, timestamp, total_cost populated"
                )
            if base_vnd is not None and base_vnd > actor.approval_limit_vnd:
                raise AuthorizationError(
                    f"Receipt amount {base_vnd} VND exceeds reviewer approval limit "
                    f"{actor.approval_limit_vnd} VND"
                )
        elif payload.decision_type in (DecisionType.REQUEST_CHANGES, DecisionType.REJECT) and (
            not payload.change_request_message or not payload.change_request_message.strip()
        ):
            raise ValidationDomainError(
                "change_request_message is required when requesting changes or rejecting"
            )

        edited_fields = self._detect_edited_fields(
            run, final_seller, final_addr, final_ts, final_cost
        )
        updated_case = snapshot.case.apply_review_decision(payload.decision_type, now_iso)
        decision = ReviewDecision(
            review_decision_id=generate_uuid7(),
            submission_version_id=payload.submission_version_id,
            reviewer_user_id=actor.user_id,
            decision_type=payload.decision_type,
            seller=final_seller,
            seller_address=final_addr,
            timestamp=final_ts,
            total_cost=final_cost,
            currency=final_currency,
            edited_fields=edited_fields,
            change_request_message=(
                payload.change_request_message.strip() if payload.change_request_message else None
            ),
            decided_at=now_iso,
            exchange_rate_to_vnd=fx_rate,
            base_total_cost_vnd=base_vnd,
            seller_tax_id=run.seller_tax_id if run else None,
            invoice_number=run.invoice_number if run else None,
            tax_amount=run.tax_amount if run else None,
        )

        event_type = (
            OutboxEventType.CASE_APPROVED_FOR_SYNC
            if payload.decision_type == DecisionType.APPROVE
            else (
                OutboxEventType.CASE_REJECTED_NOTIFICATION
                if payload.decision_type == DecisionType.REJECT
                else OutboxEventType.CHANGE_REQUEST_CONFIRMED
            )
        )
        idem_prefix = (
            "sheets_sync"
            if payload.decision_type == DecisionType.APPROVE
            else payload.decision_type.value.lower()
        )
        idempotency_key = (
            f"{idem_prefix}:{updated_case.expense_case_id}:v{latest_version.version_number}"
        )

        outbox_payload: dict[str, Any] = {
            "expense_case_id": updated_case.expense_case_id,
            "case_code": updated_case.case_code,
            "submission_version_id": latest_version.submission_version_id,
            "version_number": latest_version.version_number,
            "submitter_user_id": updated_case.submitter_user_id,
            "purpose": updated_case.purpose,
            "idempotency_key": idempotency_key,
            "decision_type": payload.decision_type.value,
            "seller": final_seller,
            "seller_address": final_addr,
            "seller_tax_id": decision.seller_tax_id,
            "timestamp": final_ts,
            "total_cost": str(final_cost) if final_cost is not None else None,
            "currency": final_currency,
            "base_total_cost_vnd": str(base_vnd) if base_vnd is not None else None,
            "change_request_message": decision.change_request_message,
            "decided_at": now_iso,
        }
        outbox_event = OutboxEvent(
            outbox_event_id=generate_uuid7(),
            event_type=event_type,
            expense_case_id=updated_case.expense_case_id,
            submission_version_id=latest_version.submission_version_id,
            idempotency_key=idempotency_key,
            payload=outbox_payload,
            event_status=OutboxStatus.PENDING,
            attempt_count=0,
            max_attempts=self._max_outbox_attempts,
            available_at=now_iso,
            locked_until=None,
            last_error=None,
            created_at=now_iso,
            dispatched_at=None,
            trace_parent=self._telemetry.current_trace_parent() if self._telemetry else None,
        )
        audit = AuditEvent(
            audit_event_id=generate_uuid7(),
            expense_case_id=updated_case.expense_case_id,
            actor_user_id=actor.user_id,
            actor_role=actor.role.value,
            action_name=f"REVIEW_{payload.decision_type.value}",
            metadata={"edited_fields": list(edited_fields)},
            occurred_at=now_iso,
        )
        await self._repo.save_review_with_outbox(
            updated_case, decision, outbox_event, audit_event=audit
        )
        if (
            self._ledger_poster is not None
            and payload.decision_type == DecisionType.APPROVE
            and base_vnd is not None
            and base_vnd > Decimal("0")
        ):
            await self._ledger_poster.post_approved_expense(
                expense_case_id=updated_case.expense_case_id,
                amount_vnd=base_vnd,
                category_code=updated_case.category_code,
                posted_by_user_id=actor.user_id,
                idempotency_key=f"ledger:{updated_case.expense_case_id}:{latest_version.submission_version_id}",
                description=f"Approved {updated_case.case_code} ({final_seller or 'vendor'})",
            )
        if self._telemetry is not None:
            self._telemetry.record_review(
                human_edited=len(edited_fields) > 0, decision_type=payload.decision_type.value
            )

        refreshed = await self._repo.get_case_snapshot(updated_case.expense_case_id)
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
