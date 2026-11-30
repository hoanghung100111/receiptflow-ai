"""Use cases handling receipt submission, versioned resubmission, authorized queries."""

import uuid
from datetime import UTC, datetime

from receiptflow.domain.entities import ExpenseCase, Job, SubmissionVersion
from receiptflow.domain.enums import JobStatus, JobType, UserRole
from receiptflow.domain.exceptions import (
    AuthorizationError,
    ResourceNotFoundError,
    ValidationDomainError,
)
from receiptflow.domain.value_objects import AuthenticatedActor
from receiptflow.ports.repositories import CaseAggregateSnapshot, CaseRepositoryPort
from receiptflow.ports.storage import ReceiptStoragePort


def _utc_now_iso() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


class SubmitReceiptUseCase:
    """Orchestrates initial receipt upload, resubmission versions, object-level reads."""

    def __init__(
        self,
        repo: CaseRepositoryPort,
        storage: ReceiptStoragePort,
        max_job_attempts: int = 3,
    ) -> None:
        self._repo = repo
        self._storage = storage
        self._max_job_attempts = max_job_attempts

    def submit_new_case(
        self,
        *,
        actor: AuthenticatedActor,
        image_bytes: bytes,
        mime_type: str,
        purpose: str,
        description: str,
    ) -> CaseAggregateSnapshot:
        """Validate uploaded receipt creating ExpenseCase v1 plus extraction Job."""
        if not purpose.strip():
            raise ValidationDomainError("Purpose is required when submitting an expense receipt")

        now_iso = _utc_now_iso()
        case_id = str(uuid.uuid4())
        case_code = f"EXP-{datetime.now(UTC).strftime('%Y%m%d')}-{case_id[:8].upper()}"

        stored = self._storage.store_receipt(
            image_bytes,
            mime_type,
            case_code=case_code,
            version_number=1,
        )
        prior_match = self._repo.find_version_by_sha256(stored.image_sha256)

        case = ExpenseCase.create_new(
            expense_case_id=case_id,
            case_code=case_code,
            submitter_user_id=actor.user_id,
            purpose=purpose,
            description=description,
            now_iso=now_iso,
        )
        version = SubmissionVersion(
            submission_version_id=str(uuid.uuid4()),
            expense_case_id=case_id,
            version_number=1,
            storage_key=stored.storage_key,
            mime_type=stored.mime_type,
            file_size_bytes=stored.file_size_bytes,
            image_sha256=stored.image_sha256,
            image_dhash=stored.image_dhash,
            sharpness_score=stored.sharpness_score,
            is_duplicate_warning=prior_match is not None,
            submitted_at=now_iso,
        )
        job = Job(
            job_id=str(uuid.uuid4()),
            job_type=JobType.RUN_EXTRACTION,
            expense_case_id=case_id,
            submission_version_id=version.submission_version_id,
            job_status=JobStatus.PENDING,
            attempt_count=0,
            max_attempts=self._max_job_attempts,
            available_at=now_iso,
            locked_until=None,
            locked_by=None,
            last_error_code=None,
            last_error_message=None,
            created_at=now_iso,
            updated_at=now_iso,
        )
        self._repo.create_case_with_job(case, version, job)
        snapshot = self._repo.get_case_snapshot(case_id)
        assert snapshot is not None
        return snapshot

    def resubmit_version(
        self,
        *,
        actor: AuthenticatedActor,
        expense_case_id: str,
        image_bytes: bytes,
        mime_type: str,
    ) -> CaseAggregateSnapshot:
        """Append version n+1 onto an existing ExpenseCase awaiting changes."""
        existing = self._repo.get_case_snapshot(expense_case_id)
        if existing is None:
            raise ResourceNotFoundError(f"ExpenseCase '{expense_case_id}' not found")
        if existing.case.submitter_user_id != actor.user_id:
            raise AuthorizationError("Only the original submitter may upload a replacement receipt")

        now_iso = _utc_now_iso()
        updated_case = existing.case.register_resubmission(now_iso)
        next_ver = updated_case.current_version_number

        stored = self._storage.store_receipt(
            image_bytes,
            mime_type,
            case_code=updated_case.case_code,
            version_number=next_ver,
        )
        prior_match = self._repo.find_version_by_sha256(stored.image_sha256)

        new_version = SubmissionVersion(
            submission_version_id=str(uuid.uuid4()),
            expense_case_id=expense_case_id,
            version_number=next_ver,
            storage_key=stored.storage_key,
            mime_type=stored.mime_type,
            file_size_bytes=stored.file_size_bytes,
            image_sha256=stored.image_sha256,
            image_dhash=stored.image_dhash,
            sharpness_score=stored.sharpness_score,
            is_duplicate_warning=prior_match is not None,
            submitted_at=now_iso,
        )
        job = Job(
            job_id=str(uuid.uuid4()),
            job_type=JobType.RUN_EXTRACTION,
            expense_case_id=expense_case_id,
            submission_version_id=new_version.submission_version_id,
            job_status=JobStatus.PENDING,
            attempt_count=0,
            max_attempts=self._max_job_attempts,
            available_at=now_iso,
            locked_until=None,
            locked_by=None,
            last_error_code=None,
            last_error_message=None,
            created_at=now_iso,
            updated_at=now_iso,
        )
        self._repo.add_version_with_job(updated_case, new_version, job)
        refreshed = self._repo.get_case_snapshot(expense_case_id)
        assert refreshed is not None
        return refreshed

    def get_case_for_actor(
        self, actor: AuthenticatedActor, expense_case_id: str
    ) -> CaseAggregateSnapshot:
        """Enforce server-side object authorization before returning case details."""
        snapshot = self._repo.get_case_snapshot(expense_case_id)
        if snapshot is None:
            raise ResourceNotFoundError(f"ExpenseCase '{expense_case_id}' not found")
        if actor.role == UserRole.SUBMITTER and snapshot.case.submitter_user_id != actor.user_id:
            raise AuthorizationError("Submitter cannot access another employee's ExpenseCase")
        return snapshot

    def list_cases_for_actor(
        self,
        actor: AuthenticatedActor,
        *,
        processing_status: str | None = None,
        limit: int = 50,
    ) -> tuple[ExpenseCase, ...]:
        """List cases scoped to actor permissions."""
        owner_filter = actor.user_id if actor.role == UserRole.SUBMITTER else None
        return self._repo.list_cases(
            submitter_user_id=owner_filter,
            processing_status=processing_status,
            limit=limit,
        )
