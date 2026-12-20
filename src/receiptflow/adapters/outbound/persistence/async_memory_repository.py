"""Asynchronous in-memory repository mirroring PostgreSQL 16 fencing, MIH, cursor semantics."""

import asyncio
from dataclasses import replace
from decimal import Decimal

from receiptflow.adapters.outbound.persistence.async_memory_queue import (
    AsyncInMemoryQueueMixin,
)
from receiptflow.adapters.outbound.persistence.async_postgres_repository import (
    decode_case_cursor,
    encode_case_cursor,
)
from receiptflow.domain.entities import (
    AuditEvent,
    ExpenseCase,
    ExpenseReport,
    ExtractionRun,
    Job,
    OutboxEvent,
    ReviewDecision,
    SubmissionVersion,
    SyncRecord,
)
from receiptflow.domain.enums import JobStatus
from receiptflow.domain.identifiers import hamming_distance_64, split_dhash_16bit_chunks
from receiptflow.ports.async_repositories import CaseListPage
from receiptflow.ports.repositories import CaseAggregateSnapshot


class AsyncInMemoryPersistenceAdapter(AsyncInMemoryQueueMixin):
    """Zero-Docker async repository for fast TDD unit tests plus local dev mode."""

    def __init__(self) -> None:
        self.cases: dict[str, ExpenseCase] = {}
        self.versions: dict[str, list[SubmissionVersion]] = {}
        self.runs: dict[str, ExtractionRun] = {}
        self.decisions: dict[str, ReviewDecision] = {}
        self.jobs: dict[str, Job] = {}
        self.outbox: dict[str, OutboxEvent] = {}
        self.sync_records: dict[tuple[str, str], SyncRecord] = {}
        self.reports: dict[str, ExpenseReport] = {}
        self.audits: dict[str, list[AuditEvent]] = {}
        self._job_signal = asyncio.Event()
        self._outbox_signal = asyncio.Event()

    async def initialize(self) -> None:
        return None

    async def close(self) -> None:
        return None

    async def ping_ready(self) -> bool:
        return True

    async def get_case_snapshot(self, expense_case_id: str) -> CaseAggregateSnapshot | None:
        """Load complete ExpenseCase aggregate projection."""
        case = self.cases.get(expense_case_id)
        if case is None:
            return None
        ver_list = tuple(
            sorted(self.versions.get(expense_case_id, []), key=lambda v: v.version_number)
        )
        ver_ids = {v.submission_version_id for v in ver_list}
        runs = {vid: r for vid, r in self.runs.items() if vid in ver_ids}
        decs = {vid: d for vid, d in self.decisions.items() if vid in ver_ids}
        syncs = tuple(s for (cid, _), s in self.sync_records.items() if cid == expense_case_id)
        return CaseAggregateSnapshot(
            case=case,
            versions=ver_list,
            extraction_runs=runs,
            review_decisions=decs,
            sync_records=syncs,
        )

    async def get_case_by_idempotency_key(
        self, submitter_user_id: str, idempotency_key: str
    ) -> CaseAggregateSnapshot | None:
        """Lookup existing ExpenseCase created under caller Idempotency-Key."""
        for case in self.cases.values():
            if (
                case.submitter_user_id == submitter_user_id
                and case.idempotency_key == idempotency_key
            ):
                return await self.get_case_snapshot(case.expense_case_id)
        return None

    async def list_cases_page(
        self,
        *,
        submitter_user_id: str | None = None,
        processing_status: str | None = None,
        expense_report_id: str | None = None,
        cursor: str | None = None,
        limit: int = 50,
    ) -> CaseListPage:
        """List ExpenseCase summaries using keyset cursor pagination."""
        items = list(self.cases.values())
        if submitter_user_id is not None:
            items = [c for c in items if c.submitter_user_id == submitter_user_id]
        if processing_status is not None:
            items = [c for c in items if c.processing_status == processing_status]
        if expense_report_id is not None:
            items = [c for c in items if c.expense_report_id == expense_report_id]
        items.sort(key=lambda c: (c.created_at, c.expense_case_id), reverse=True)

        if cursor:
            parsed = decode_case_cursor(cursor)
            if parsed is not None:
                cur_ts, cur_id = parsed
                items = [c for c in items if (c.created_at, c.expense_case_id) < (cur_ts, cur_id)]

        has_more = len(items) > limit
        page = tuple(items[:limit])
        next_cur = (
            encode_case_cursor(page[-1].created_at, page[-1].expense_case_id)
            if (has_more and page)
            else None
        )
        return CaseListPage(items=page, next_cursor=next_cur)

    async def find_version_by_sha256(self, image_sha256: str) -> SubmissionVersion | None:
        """Lookup SubmissionVersion matching exact SHA-256 digest."""
        for ver_list in self.versions.values():
            for ver in ver_list:
                if ver.image_sha256 == image_sha256:
                    return ver
        return None

    async def find_visual_duplicate_dhash(
        self,
        dhash_hex: str,
        *,
        max_hamming: int = 5,
        exclude_case_id: str | None = None,
    ) -> SubmissionVersion | None:
        """Find visually similar receipt via 4-bucket Multi-Index Hashing plus Hamming distance."""
        if not dhash_hex.strip():
            return None
        target_chunks = split_dhash_16bit_chunks(dhash_hex)
        best: tuple[int, SubmissionVersion] | None = None
        for cid, ver_list in self.versions.items():
            if exclude_case_id and cid == exclude_case_id:
                continue
            for ver in ver_list:
                if not ver.image_dhash.strip():
                    continue
                cand_chunks = split_dhash_16bit_chunks(ver.image_dhash)
                if not any(a == b for a, b in zip(target_chunks, cand_chunks, strict=True)):
                    continue
                dist = hamming_distance_64(dhash_hex, ver.image_dhash)
                if dist <= max_hamming and (best is None or dist < best[0]):
                    best = (dist, ver)
        return best[1] if best is not None else None

    async def has_semantic_duplicate(
        self,
        *,
        expense_case_id: str,
        seller_normalized: str | None,
        receipt_date_iso: str | None,
        total_cost: Decimal | None,
        seller_tax_id: str | None = None,
        invoice_number: str | None = None,
    ) -> bool:
        """Check whether another ExpenseCase shares identical tax-invoice or receipt tuple."""
        ver_to_case = {
            v.submission_version_id: cid for cid, vlist in self.versions.items() for v in vlist
        }
        for vid, run in self.runs.items():
            other_case = ver_to_case.get(vid)
            if other_case is None or other_case == expense_case_id:
                continue
            if (
                seller_tax_id
                and invoice_number
                and run.seller_tax_id == seller_tax_id
                and run.invoice_number == invoice_number
            ):
                return True
            if (
                seller_normalized
                and receipt_date_iso
                and total_cost is not None
                and run.seller_normalized
                and run.seller_normalized.casefold() == seller_normalized.casefold()
                and run.timestamp_normalized
                and run.timestamp_normalized[:10] == receipt_date_iso[:10]
                and run.total_cost_normalized == total_cost
            ):
                return True
        return False

    async def create_case_with_job(
        self,
        case: ExpenseCase,
        version: SubmissionVersion,
        job: Job,
        audit_event: AuditEvent | None = None,
    ) -> None:
        """Atomically persist ExpenseCase, v1 SubmissionVersion, Job, plus signal."""
        self.cases[case.expense_case_id] = case
        self.versions[case.expense_case_id] = [version]
        self.jobs[job.job_id] = job
        if audit_event is not None:
            self.audits.setdefault(case.expense_case_id, []).append(audit_event)
        self._job_signal.set()

    async def add_version_with_job(
        self,
        updated_case: ExpenseCase,
        new_version: SubmissionVersion,
        job: Job,
        audit_event: AuditEvent | None = None,
    ) -> None:
        """Atomically append resubmitted version, Job, plus signal."""
        self.cases[updated_case.expense_case_id] = updated_case
        self.versions.setdefault(updated_case.expense_case_id, []).append(new_version)
        self.jobs[job.job_id] = job
        if audit_event is not None:
            self.audits.setdefault(updated_case.expense_case_id, []).append(audit_event)
        self._job_signal.set()

    async def save_extraction_outcome(
        self,
        updated_case: ExpenseCase,
        extraction_run: ExtractionRun,
        job: Job,
        *,
        auto_decision: ReviewDecision | None = None,
        auto_outbox: OutboxEvent | None = None,
    ) -> bool:
        """Persist ExtractionRun verifying job lease_epoch fencing token returning True if won."""
        existing = self.jobs.get(job.job_id)
        if existing is None or existing.lease_epoch != job.lease_epoch:
            return False
        if job.locked_by is not None and existing.locked_by != job.locked_by:
            return False

        self.jobs[job.job_id] = replace(
            existing,
            job_status=JobStatus.DEAD_LETTER
            if job.job_status == JobStatus.DEAD_LETTER
            else JobStatus.SUCCEEDED,
            locked_until=None,
            locked_by=None,
            updated_at=extraction_run.created_at,
        )
        self.cases[updated_case.expense_case_id] = updated_case
        self.runs[extraction_run.submission_version_id] = extraction_run
        if auto_decision is not None:
            self.decisions[auto_decision.submission_version_id] = auto_decision
        if auto_outbox is not None:
            self.outbox[auto_outbox.outbox_event_id] = auto_outbox
            self._outbox_signal.set()
        return True

    async def update_case_state(
        self, updated_case: ExpenseCase, audit_event: AuditEvent | None = None
    ) -> None:
        self.cases[updated_case.expense_case_id] = updated_case
        if audit_event is not None:
            self.audits.setdefault(updated_case.expense_case_id, []).append(audit_event)

    async def save_review_with_outbox(
        self,
        updated_case: ExpenseCase,
        decision: ReviewDecision,
        outbox_event: OutboxEvent | None,
        audit_event: AuditEvent | None = None,
    ) -> None:
        """Atomically persist ReviewDecision, AuditEvent, plus optional OutboxEvent."""
        self.cases[updated_case.expense_case_id] = updated_case
        self.decisions[decision.submission_version_id] = decision
        if audit_event is not None:
            self.audits.setdefault(updated_case.expense_case_id, []).append(audit_event)
        if outbox_event is not None:
            self.outbox[outbox_event.outbox_event_id] = outbox_event
            self._outbox_signal.set()

    async def save_sync_callback(self, updated_case: ExpenseCase, sync_record: SyncRecord) -> None:
        self.cases[updated_case.expense_case_id] = updated_case
        self.sync_records[(sync_record.expense_case_id, sync_record.target_system)] = sync_record

    async def create_expense_report(self, report: ExpenseReport) -> None:
        self.reports[report.expense_report_id] = report

    async def list_expense_reports(
        self, *, submitter_user_id: str | None = None, limit: int = 50
    ) -> tuple[ExpenseReport, ...]:
        items = [
            r
            for r in self.reports.values()
            if not submitter_user_id or r.submitter_user_id == submitter_user_id
        ]
        items.sort(key=lambda r: r.created_at, reverse=True)
        return tuple(items[:limit])

    async def list_audit_events(self, expense_case_id: str) -> tuple[AuditEvent, ...]:
        return tuple(self.audits.get(expense_case_id, []))
