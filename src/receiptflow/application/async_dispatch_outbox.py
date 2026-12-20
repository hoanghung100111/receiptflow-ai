"""Asynchronous transactional outbox dispatcher supporting direct Sheets or n8n callbacks."""

import asyncio
import logging
from datetime import UTC, datetime

from receiptflow.domain.entities import OutboxEvent, SyncRecord
from receiptflow.domain.enums import OutboxEventType, SyncStatus
from receiptflow.domain.exceptions import ExternalDependencyError, ResourceNotFoundError
from receiptflow.domain.identifiers import generate_uuid7
from receiptflow.ports.async_repositories import (
    AsyncCaseRepositoryPort,
    AsyncOutboxRepositoryPort,
)
from receiptflow.ports.automation import AsyncSyncSinkPort
from receiptflow.ports.telemetry import TelemetryPort

logger = logging.getLogger(__name__)


def _utc_now_iso() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


class AsyncSyncWorkflowUseCase:
    """Concurrently dispatches outbox events reconciling Direct Sheets or webhook callbacks."""

    def __init__(
        self,
        *,
        repo: AsyncCaseRepositoryPort,
        outbox: AsyncOutboxRepositoryPort,
        sink: AsyncSyncSinkPort,
        telemetry: TelemetryPort | None = None,
        lease_seconds: int = 45,
        retry_backoff_seconds: float = 3.0,
        concurrency: int = 10,
    ) -> None:
        self._repo = repo
        self._outbox = outbox
        self._sink = sink
        self._telemetry = telemetry
        self._lease_seconds = lease_seconds
        self._retry_backoff = retry_backoff_seconds
        self._sem = asyncio.Semaphore(max(1, concurrency))

    async def dispatch_pending_outbox(self, worker_id: str, limit: int = 20) -> int:
        """Claim pending outbox events dispatching concurrently returning count succeeded."""
        now_iso = _utc_now_iso()
        events = await self._outbox.claim_pending_events(
            worker_id, limit, self._lease_seconds, now_iso
        )
        if not events:
            return 0

        results = await asyncio.gather(*(self._dispatch_one(ev) for ev in events))
        return sum(1 for ok in results if ok)

    async def _dispatch_one(self, event: OutboxEvent) -> bool:
        async with self._sem:
            try:
                sink_res = await self._sink.dispatch_event_async(event)
            except ExternalDependencyError as exc:
                backoff = self._retry_backoff * (2 ** max(0, event.attempt_count - 1))
                await self._outbox.record_dispatch_failure(
                    event,
                    error_message=str(exc),
                    backoff_seconds=backoff,
                    now_iso=_utc_now_iso(),
                )
                if self._telemetry is not None:
                    self._telemetry.record_sync(succeeded=False)
                logger.warning("Outbox event %s dispatch failed: %s", event.outbox_event_id, exc)
                return False

            done_iso = _utc_now_iso()
            if (
                sink_res.is_direct_final_sync
                and event.event_type == OutboxEventType.CASE_APPROVED_FOR_SYNC
            ):
                snap = await self._repo.get_case_snapshot(event.expense_case_id)
                updated_case = (
                    snap.case.apply_sync_outcome(SyncStatus.SYNCED, done_iso)
                    if snap is not None
                    else None
                )
                sync_rec = SyncRecord(
                    sync_record_id=generate_uuid7(),
                    expense_case_id=event.expense_case_id,
                    submission_version_id=event.submission_version_id,
                    idempotency_key=event.idempotency_key,
                    target_system=sink_res.target_system,
                    external_row_ref=sink_res.external_row_ref,
                    sync_status=SyncStatus.SYNCED,
                    n8n_execution_id=sink_res.execution_id,
                    error_detail=None,
                    synced_at=done_iso,
                )
                await self._outbox.mark_dispatched(
                    event.outbox_event_id,
                    done_iso,
                    updated_case=updated_case,
                    sync_record=sync_rec,
                )
                if self._telemetry is not None:
                    self._telemetry.record_sync(
                        succeeded=True, target_system=sink_res.target_system
                    )
                return True

            await self._outbox.mark_dispatched(event.outbox_event_id, done_iso)
            return True

    async def handle_n8n_sync_callback(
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
        """Idempotently record external webhook callback without mutating APPROVED status."""
        snapshot = await self._repo.get_case_snapshot(expense_case_id)
        if snapshot is None:
            raise ResourceNotFoundError(f"ExpenseCase '{expense_case_id}' not found")

        now_iso = _utc_now_iso()
        outcome = SyncStatus.SYNCED if succeeded else SyncStatus.SYNC_FAILED
        updated_case = snapshot.case.apply_sync_outcome(outcome, now_iso)
        existing = next(
            (r for r in snapshot.sync_records if r.idempotency_key == idempotency_key),
            None,
        )
        sync_record = SyncRecord(
            sync_record_id=existing.sync_record_id if existing else generate_uuid7(),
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
        await self._repo.save_sync_callback(updated_case, sync_record)
        if self._telemetry is not None:
            self._telemetry.record_sync(succeeded=succeeded, target_system="GOOGLE_SHEETS")
        return sync_record
