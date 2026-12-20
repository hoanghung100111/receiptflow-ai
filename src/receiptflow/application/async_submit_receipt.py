"""Asynchronous receipt submission, resubmission, soft-lock claim, withdrawal use cases."""

import asyncio
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from receiptflow.application.extraction_artifacts import (
    build_audit_event,
    build_extraction_job,
    build_submission_version,
)
from receiptflow.domain.entities import ExpenseCase, ExpenseReport
from receiptflow.domain.enums import UserRole
from receiptflow.domain.exceptions import (
    AuthorizationError,
    ResourceNotFoundError,
    ValidationDomainError,
)
from receiptflow.domain.identifiers import generate_uuid7
from receiptflow.domain.value_objects import AuthenticatedActor
from receiptflow.ports.async_repositories import AsyncCaseRepositoryPort, CaseListPage
from receiptflow.ports.repositories import CaseAggregateSnapshot
from receiptflow.ports.storage import ReceiptStoragePort
from receiptflow.ports.telemetry import TelemetryPort


def _utc_now_iso() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


class AsyncSubmitReceiptUseCase:
    """Orchestrates non-blocking upload, 2-layer ingest dedup, claim locks, cursor queries."""

    def __init__(
        self,
        repo: AsyncCaseRepositoryPort,
        storage: ReceiptStoragePort,
        *,
        telemetry: TelemetryPort | None = None,
        max_job_attempts: int = 3,
        claim_ttl_seconds: int = 300,
    ) -> None:
        self._repo = repo
        self._storage = storage
        self._telemetry = telemetry
        self._max_job_attempts = max_job_attempts
        self._claim_ttl = claim_ttl_seconds

    async def submit_new_case(
        self,
        *,
        actor: AuthenticatedActor,
        image_bytes: bytes,
        mime_type: str,
        purpose: str,
        description: str,
        category_code: str = "GENERAL",
        expense_report_id: str | None = None,
        idempotency_key: str | None = None,
        allow_external_api: bool = True,
        extra_frames: Sequence[bytes] = (),
    ) -> CaseAggregateSnapshot:
        """Create ExpenseCase v1 off-loading image prep to worker thread."""
        if not purpose.strip():
            raise ValidationDomainError("Purpose is required when submitting an expense receipt")

        if idempotency_key:
            existing = await self._repo.get_case_by_idempotency_key(actor.user_id, idempotency_key)
            if existing is not None:
                return existing

        now_iso = _utc_now_iso()
        case_id = generate_uuid7()
        case_code = f"EXP-{datetime.now(UTC).strftime('%Y%m%d')}-{case_id[-8:].upper()}"

        if extra_frames and hasattr(self._storage, "store_multi_shot_receipt"):
            stored = await asyncio.to_thread(
                self._storage.store_multi_shot_receipt,
                (image_bytes, *extra_frames),
                case_code=case_code,
                version_number=1,
            )
        else:
            stored = await asyncio.to_thread(
                self._storage.store_receipt,
                image_bytes,
                mime_type,
                case_code=case_code,
                version_number=1,
            )

        prior_sha = await self._repo.find_version_by_sha256(stored.image_sha256)
        prior_vis = (
            None
            if prior_sha is not None or not stored.image_dhash
            else await self._repo.find_visual_duplicate_dhash(stored.image_dhash, max_hamming=5)
        )
        dup_ref = prior_sha or prior_vis

        case = ExpenseCase.create_new(
            expense_case_id=case_id,
            case_code=case_code,
            submitter_user_id=actor.user_id,
            purpose=purpose,
            description=description,
            now_iso=now_iso,
            expense_report_id=expense_report_id,
            category_code=category_code,
            idempotency_key=idempotency_key,
        )
        version = build_submission_version(
            expense_case_id=case_id,
            version_number=1,
            stored=stored,
            now_iso=now_iso,
            allow_external_api=allow_external_api,
            duplicate_of=dup_ref,
        )
        ver_id = version.submission_version_id
        job = build_extraction_job(
            expense_case_id=case_id,
            submission_version_id=ver_id,
            max_attempts=self._max_job_attempts,
            now_iso=now_iso,
            trace_parent=self._telemetry.current_trace_parent() if self._telemetry else None,
        )
        audit = build_audit_event(
            expense_case_id=case_id,
            actor_user_id=actor.user_id,
            actor_role=actor.role.value,
            action_name="CASE_SUBMITTED",
            metadata={"version_number": 1, "source_kind": stored.source_kind.value},
            now_iso=now_iso,
        )
        await self._repo.create_case_with_job(case, version, job, audit_event=audit)
        snapshot = await self._repo.get_case_snapshot(case_id)
        assert snapshot is not None
        return snapshot

    async def resubmit_version(
        self,
        *,
        actor: AuthenticatedActor,
        expense_case_id: str,
        image_bytes: bytes,
        mime_type: str,
        allow_external_api: bool = True,
    ) -> CaseAggregateSnapshot:
        """Append replacement version n+1 onto an existing ExpenseCase awaiting changes."""
        existing = await self._repo.get_case_snapshot(expense_case_id)
        if existing is None:
            raise ResourceNotFoundError(f"ExpenseCase '{expense_case_id}' not found")
        if existing.case.submitter_user_id != actor.user_id:
            raise AuthorizationError("Only the original submitter may upload a replacement receipt")

        now_iso = _utc_now_iso()
        updated_case = existing.case.register_resubmission(now_iso)
        next_ver = updated_case.current_version_number

        stored = await asyncio.to_thread(
            self._storage.store_receipt,
            image_bytes,
            mime_type,
            case_code=updated_case.case_code,
            version_number=next_ver,
        )
        prior_sha = await self._repo.find_version_by_sha256(stored.image_sha256)
        new_version = build_submission_version(
            expense_case_id=expense_case_id,
            version_number=next_ver,
            stored=stored,
            now_iso=now_iso,
            allow_external_api=allow_external_api,
            duplicate_of=prior_sha,
        )
        ver_id = new_version.submission_version_id
        job = build_extraction_job(
            expense_case_id=expense_case_id,
            submission_version_id=ver_id,
            max_attempts=self._max_job_attempts,
            now_iso=now_iso,
            trace_parent=self._telemetry.current_trace_parent() if self._telemetry else None,
        )
        audit = build_audit_event(
            expense_case_id=expense_case_id,
            actor_user_id=actor.user_id,
            actor_role=actor.role.value,
            action_name="VERSION_RESUBMITTED",
            metadata={"version_number": next_ver},
            now_iso=now_iso,
        )
        await self._repo.add_version_with_job(updated_case, new_version, job, audit_event=audit)
        refreshed = await self._repo.get_case_snapshot(expense_case_id)
        assert refreshed is not None
        return refreshed

    async def withdraw_case(
        self, actor: AuthenticatedActor, expense_case_id: str
    ) -> CaseAggregateSnapshot:
        """Allow original submitter to withdraw an undecided ExpenseCase."""
        existing = await self._repo.get_case_snapshot(expense_case_id)
        if existing is None:
            raise ResourceNotFoundError(f"ExpenseCase '{expense_case_id}' not found")
        now_iso = _utc_now_iso()
        withdrawn = existing.case.withdraw(actor.user_id, now_iso)
        audit = build_audit_event(
            expense_case_id=expense_case_id,
            actor_user_id=actor.user_id,
            actor_role=actor.role.value,
            action_name="CASE_WITHDRAWN",
            metadata={},
            now_iso=now_iso,
        )
        await self._repo.update_case_state(withdrawn, audit_event=audit)
        refreshed = await self._repo.get_case_snapshot(expense_case_id)
        assert refreshed is not None
        return refreshed

    async def claim_case_for_review(
        self, actor: AuthenticatedActor, expense_case_id: str
    ) -> CaseAggregateSnapshot:
        """Acquire soft-lock review claim on READY_FOR_REVIEW ExpenseCase."""
        if actor.role not in (UserRole.REVIEWER, UserRole.ADMIN):
            raise AuthorizationError("Only REVIEWER or ADMIN actors may claim ExpenseCases")
        existing = await self._repo.get_case_snapshot(expense_case_id)
        if existing is None:
            raise ResourceNotFoundError(f"ExpenseCase '{expense_case_id}' not found")
        now_dt = datetime.now(UTC)
        now_iso = now_dt.strftime("%Y-%m-%dT%H:%M:%SZ")
        expires_iso = (now_dt + timedelta(seconds=self._claim_ttl)).strftime("%Y-%m-%dT%H:%M:%SZ")
        claimed = existing.case.claim_for_review(
            actor.user_id, now_iso, expires_iso, force=actor.can_force_reclaim
        )
        audit = build_audit_event(
            expense_case_id=expense_case_id,
            actor_user_id=actor.user_id,
            actor_role=actor.role.value,
            action_name="CASE_CLAIMED",
            metadata={"claim_expires_at": expires_iso},
            now_iso=now_iso,
        )
        await self._repo.update_case_state(claimed, audit_event=audit)
        refreshed = await self._repo.get_case_snapshot(expense_case_id)
        assert refreshed is not None
        return refreshed

    async def get_case_for_actor(
        self, actor: AuthenticatedActor, expense_case_id: str
    ) -> CaseAggregateSnapshot:
        snapshot = await self._repo.get_case_snapshot(expense_case_id)
        if snapshot is None:
            raise ResourceNotFoundError(f"ExpenseCase '{expense_case_id}' not found")
        if actor.role == UserRole.SUBMITTER and snapshot.case.submitter_user_id != actor.user_id:
            raise AuthorizationError("Submitter cannot access another employee's ExpenseCase")
        return snapshot

    async def list_cases_page_for_actor(
        self,
        actor: AuthenticatedActor,
        *,
        processing_status: str | None = None,
        expense_report_id: str | None = None,
        cursor: str | None = None,
        limit: int = 50,
    ) -> CaseListPage:
        owner = actor.user_id if actor.role == UserRole.SUBMITTER else None
        return await self._repo.list_cases_page(
            submitter_user_id=owner,
            processing_status=processing_status,
            expense_report_id=expense_report_id,
            cursor=cursor,
            limit=limit,
        )

    async def create_report(
        self, *, actor: AuthenticatedActor, title: str, advance_amount_vnd: Decimal = Decimal("0")
    ) -> ExpenseReport:
        """Create ExpenseReport trip envelope for grouping related receipts."""
        if not title.strip():
            raise ValidationDomainError("ExpenseReport title is required")
        now_iso = _utc_now_iso()
        rep_id = generate_uuid7()
        code = f"REP-{datetime.now(UTC).strftime('%Y%m%d')}-{rep_id[-6:].upper()}"
        report = ExpenseReport(
            rep_id, code, actor.user_id, title.strip(), advance_amount_vnd, "OPEN", now_iso, now_iso
        )
        await self._repo.create_expense_report(report)
        return report

    async def list_reports_for_actor(
        self, actor: AuthenticatedActor, *, limit: int = 50
    ) -> tuple[ExpenseReport, ...]:
        """List ExpenseReport envelopes visible to actor."""
        owner = actor.user_id if actor.role == UserRole.SUBMITTER else None
        return await self._repo.list_expense_reports(submitter_user_id=owner, limit=limit)
