"""In-memory asynchronous fenced job queue plus transactional outbox mixin."""

import asyncio
from collections.abc import Sequence
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

from receiptflow.adapters.outbound.persistence.postgres_v2_mappers import (
    parse_iso_dt,
    to_iso_utc,
)
from receiptflow.domain.entities import (
    ExpenseCase,
    Job,
    OutboxEvent,
    SubmissionVersion,
    SyncRecord,
)
from receiptflow.domain.enums import CaseProcessingStatus, JobStatus, OutboxStatus
from receiptflow.ports.async_repositories import ClaimedJobBundle


class AsyncInMemoryQueueMixin:
    """Implements AsyncJobQueuePort plus AsyncOutboxRepositoryPort in memory."""

    cases: dict[str, ExpenseCase]
    versions: dict[str, list[SubmissionVersion]]
    jobs: dict[str, Job]
    outbox: dict[str, OutboxEvent]
    sync_records: dict[tuple[str, str], SyncRecord]
    _job_signal: asyncio.Event
    _outbox_signal: asyncio.Event

    async def claim_next_job_bundle(
        self, worker_id: str, lease_seconds: int, now_iso: str
    ) -> ClaimedJobBundle | None:
        """Atomically claim next due job incrementing lease_epoch."""
        now_dt = parse_iso_dt(now_iso)
        lease_iso = to_iso_utc(now_dt + timedelta(seconds=lease_seconds))

        for job_id, job in sorted(self.jobs.items(), key=lambda item: item[1].available_at):
            can_pending = (
                job.job_status == JobStatus.PENDING and parse_iso_dt(job.available_at) <= now_dt
            )
            can_reap = (
                job.job_status == JobStatus.RUNNING
                and job.locked_until is not None
                and parse_iso_dt(job.locked_until) <= now_dt
            )
            if not (can_pending or can_reap):
                continue

            claimed = replace(
                job,
                job_status=JobStatus.RUNNING,
                attempt_count=job.attempt_count + 1,
                lease_epoch=job.lease_epoch + 1,
                locked_until=lease_iso,
                locked_by=worker_id,
                updated_at=now_iso,
            )
            self.jobs[job_id] = claimed
            case = self.cases.get(job.expense_case_id)
            if case is None:
                return None
            if case.processing_status in (
                CaseProcessingStatus.SUBMITTED,
                CaseProcessingStatus.EXTRACTING,
            ):
                case = case.mark_extracting(now_iso)
                self.cases[case.expense_case_id] = case

            ver = next(
                (
                    v
                    for v in self.versions.get(job.expense_case_id, [])
                    if v.submission_version_id == job.submission_version_id
                ),
                None,
            )
            if ver is None:
                return None
            return ClaimedJobBundle(job=claimed, version=ver, case=case)
        return None

    async def renew_job_lease(
        self, job_id: str, worker_id: str, lease_epoch: int, lease_seconds: int
    ) -> bool:
        """Extend active job lease verifying worker ownership plus fencing epoch."""
        existing = self.jobs.get(job_id)
        if (
            existing is None
            or existing.job_status != JobStatus.RUNNING
            or existing.locked_by != worker_id
            or existing.lease_epoch != lease_epoch
        ):
            return False
        now_dt = datetime.now(UTC)
        self.jobs[job_id] = replace(
            existing,
            locked_until=to_iso_utc(now_dt + timedelta(seconds=lease_seconds)),
            updated_at=to_iso_utc(now_dt),
        )
        return True

    async def save_job_checkpoint(
        self,
        job_id: str,
        worker_id: str,
        lease_epoch: int,
        checkpoint: dict[str, Any],
        lease_seconds: int,
    ) -> bool:
        """Persist intermediate OCR step checkpoint while extending lease."""
        existing = self.jobs.get(job_id)
        if (
            existing is None
            or existing.job_status != JobStatus.RUNNING
            or existing.locked_by != worker_id
            or existing.lease_epoch != lease_epoch
        ):
            return False
        now_dt = datetime.now(UTC)
        self.jobs[job_id] = replace(
            existing,
            checkpoint=dict(checkpoint),
            locked_until=to_iso_utc(now_dt + timedelta(seconds=lease_seconds)),
            updated_at=to_iso_utc(now_dt),
        )
        return True

    async def reschedule_or_dead_letter(
        self,
        job: Job,
        *,
        error_code: str,
        error_message: str,
        retryable: bool,
        backoff_seconds: float,
        now_iso: str,
    ) -> Job:
        """Reschedule failed job or move to DEAD_LETTER verifying lease_epoch."""
        now_dt = parse_iso_dt(now_iso)
        can_retry = retryable and job.attempt_count < job.max_attempts
        status = JobStatus.PENDING if can_retry else JobStatus.DEAD_LETTER
        next_iso = to_iso_utc(now_dt + timedelta(seconds=backoff_seconds)) if can_retry else now_iso
        updated = replace(
            job,
            job_status=status,
            available_at=next_iso,
            locked_until=None,
            locked_by=None,
            last_error_code=error_code,
            last_error_message=error_message,
            updated_at=now_iso,
        )
        existing = self.jobs.get(job.job_id)
        if existing is not None and existing.lease_epoch == job.lease_epoch:
            self.jobs[job.job_id] = updated
        return updated

    async def claim_pending_events(
        self, worker_id: str, limit: int, lease_seconds: int, now_iso: str
    ) -> tuple[OutboxEvent, ...]:
        """Atomically claim pending outbox events incrementing lease_epoch."""
        now_dt = parse_iso_dt(now_iso)
        lease_iso = to_iso_utc(now_dt + timedelta(seconds=lease_seconds))
        claimed: list[OutboxEvent] = []
        for eid, ev in sorted(self.outbox.items(), key=lambda item: item[1].available_at):
            if len(claimed) >= limit:
                break
            can_pending = (
                ev.event_status == OutboxStatus.PENDING and parse_iso_dt(ev.available_at) <= now_dt
            )
            can_reap = (
                ev.event_status == OutboxStatus.RUNNING
                and ev.locked_until is not None
                and parse_iso_dt(ev.locked_until) <= now_dt
            )
            if can_pending or can_reap:
                upd = replace(
                    ev,
                    event_status=OutboxStatus.RUNNING,
                    attempt_count=ev.attempt_count + 1,
                    lease_epoch=ev.lease_epoch + 1,
                    locked_by=worker_id,
                    locked_until=lease_iso,
                )
                self.outbox[eid] = upd
                claimed.append(upd)
        return tuple(claimed)

    async def mark_dispatched(
        self,
        outbox_event_id: str,
        now_iso: str,
        *,
        updated_case: ExpenseCase | None = None,
        sync_record: SyncRecord | None = None,
    ) -> None:
        """Mark outbox event DISPATCHED optionally recording direct sink outcome."""
        ev = self.outbox[outbox_event_id]
        self.outbox[outbox_event_id] = replace(
            ev,
            event_status=OutboxStatus.DISPATCHED,
            locked_until=None,
            locked_by=None,
            dispatched_at=now_iso,
        )
        if updated_case is not None and sync_record is not None:
            self.cases[updated_case.expense_case_id] = updated_case
            self.sync_records[(sync_record.expense_case_id, sync_record.target_system)] = (
                sync_record
            )

    async def record_dispatch_failure(
        self,
        event: OutboxEvent,
        *,
        error_message: str,
        backoff_seconds: float,
        now_iso: str,
    ) -> OutboxEvent:
        """Schedule outbox retry or mark FAILED when max_attempts is reached."""
        now_dt = parse_iso_dt(now_iso)
        can_retry = event.attempt_count < event.max_attempts
        status = OutboxStatus.PENDING if can_retry else OutboxStatus.FAILED
        next_iso = to_iso_utc(now_dt + timedelta(seconds=backoff_seconds)) if can_retry else now_iso
        updated = replace(
            event,
            event_status=status,
            available_at=next_iso,
            locked_until=None,
            locked_by=None,
            last_error=error_message,
        )
        self.outbox[event.outbox_event_id] = updated
        return updated

    async def list_events_for_case(self, expense_case_id: str) -> Sequence[OutboxEvent]:
        """Return outbox events associated with an ExpenseCase."""
        return [e for e in self.outbox.values() if e.expense_case_id == expense_case_id]

    async def list_recent_jobs(self, *, limit: int = 50) -> tuple[Job, ...]:
        """Return most recent extraction jobs ordered newest first."""
        items = sorted(self.jobs.values(), key=lambda j: j.created_at, reverse=True)
        return tuple(items[:limit])

    async def list_recent_outbox_events(self, *, limit: int = 50) -> tuple[OutboxEvent, ...]:
        """Return most recent outbox events ordered newest first."""
        items = sorted(self.outbox.values(), key=lambda e: e.created_at, reverse=True)
        return tuple(items[:limit])

    async def requeue_outbox_event(self, outbox_event_id: str) -> bool:
        """Reset an outbox event to PENDING with attempt_count=0 and wake dispatcher."""
        ev = self.outbox.get(outbox_event_id)
        if ev is None:
            return False
        self.outbox[outbox_event_id] = replace(
            ev,
            event_status=OutboxStatus.PENDING,
            attempt_count=0,
            locked_until=None,
            last_error=None,
        )
        self._outbox_signal.set()
        return True

    async def wait_for_job_signal(self, timeout_seconds: float) -> None:
        """Await in-memory asyncio job event signal or timeout."""
        try:
            await asyncio.wait_for(self._job_signal.wait(), timeout=timeout_seconds)
        except TimeoutError:
            return
        finally:
            self._job_signal.clear()

    async def wait_for_outbox_signal(self, timeout_seconds: float) -> None:
        """Await in-memory asyncio outbox event signal or timeout."""
        try:
            await asyncio.wait_for(self._outbox_signal.wait(), timeout=timeout_seconds)
        except TimeoutError:
            return
        finally:
            self._outbox_signal.clear()
