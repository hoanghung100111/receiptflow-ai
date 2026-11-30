"""Transactional outbox dispatcher plus idempotent n8n synchronization callback handler."""

import logging
import uuid
from datetime import UTC, datetime

from receiptflow.domain.entities import SyncRecord
from receiptflow.domain.enums import SyncStatus
from receiptflow.domain.exceptions import ExternalDependencyError, ResourceNotFoundError
from receiptflow.domain.telemetry_aggregator import TelemetryAggregator
from receiptflow.ports.automation import AutomationWebhookPort
from receiptflow.ports.repositories import CaseRepositoryPort, OutboxRepositoryPort

logger = logging.getLogger(__name__)


def _utc_now_iso() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


class SyncWorkflowUseCase:
    """Delivers outbox events to n8n while reconciling Google Sheets sync callbacks."""

    def __init__(
        self,
        *,
        repo: CaseRepositoryPort,
        outbox: OutboxRepositoryPort,
        webhook: AutomationWebhookPort,
        telemetry: TelemetryAggregator,
        lease_seconds: int = 45,
        retry_backoff_seconds: float = 3.0,
    ) -> None:
        self._repo = repo
        self._outbox = outbox
        self._webhook = webhook
        self._telemetry = telemetry
        self._lease_seconds = lease_seconds
        self._retry_backoff_seconds = retry_backoff_seconds

    def dispatch_pending_outbox(self, limit: int = 20) -> int:
        """Claim pending outbox records dispatching webhooks returning count succeeded."""
        now_iso = _utc_now_iso()
        events = self._outbox.claim_pending_events(limit, self._lease_seconds, now_iso)
        succeeded_count = 0

        for ev in events:
            try:
                self._webhook.dispatch_event(ev)
                self._outbox.mark_dispatched(ev.outbox_event_id, _utc_now_iso())
                succeeded_count += 1
            except ExternalDependencyError as exc:
                backoff = self._retry_backoff_seconds * (2 ** max(0, ev.attempt_count - 1))
                self._outbox.record_dispatch_failure(
                    ev,
                    error_message=str(exc),
                    backoff_seconds=backoff,
                    now_iso=_utc_now_iso(),
                )
                logger.warning("Outbox event %s dispatch failed: %s", ev.outbox_event_id, exc)
        return succeeded_count

    def handle_n8n_sync_callback(
        self,
        *,
        expense_case_id: str,
        submission_version_id: str,
        idempotency_key: str,
        succeeded: bool,
        external_row_ref: str | None,
        n8n_execution_id: str | None,
        error_detail: str | None,
    ) -> SyncRecord:
        """Idempotently record Google Sheets sync outcome without mutating APPROVED status."""
        snapshot = self._repo.get_case_snapshot(expense_case_id)
        if snapshot is None:
            raise ResourceNotFoundError(f"ExpenseCase '{expense_case_id}' not found")

        now_iso = _utc_now_iso()
        outcome = SyncStatus.SYNCED if succeeded else SyncStatus.SYNC_FAILED
        updated_case = snapshot.case.apply_sync_outcome(outcome, now_iso)

        existing = next(
            (r for r in snapshot.sync_records if r.idempotency_key == idempotency_key),
            None,
        )
        record_id = existing.sync_record_id if existing is not None else str(uuid.uuid4())

        sync_record = SyncRecord(
            sync_record_id=record_id,
            expense_case_id=expense_case_id,
            submission_version_id=submission_version_id,
            idempotency_key=idempotency_key,
            target_system="GOOGLE_SHEETS",
            external_row_ref=external_row_ref,
            sync_status=outcome,
            n8n_execution_id=n8n_execution_id,
            error_detail=error_detail,
            synced_at=now_iso,
        )
        self._repo.save_sync_callback(updated_case, sync_record)
        self._telemetry.record_sync(succeeded=succeeded)
        return sync_record
