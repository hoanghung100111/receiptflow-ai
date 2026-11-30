"""Optional PostgreSQL SKIP LOCKED contract test executed when TEST_POSTGRES_URL is set."""

import os
from pathlib import Path

import pytest

from receiptflow.adapters.outbound.persistence.postgres_repository import (
    PostgresPersistenceAdapter,
)
from receiptflow.domain.entities import ExpenseCase, Job, SubmissionVersion
from receiptflow.domain.enums import JobStatus, JobType


@pytest.mark.skipif(
    not os.environ.get("TEST_POSTGRES_URL"),
    reason="TEST_POSTGRES_URL not configured in local environment (runs in CI postgres service)",
)
def test_postgres_skip_locked_queue_contract() -> None:
    dsn = os.environ["TEST_POSTGRES_URL"]
    repo_root = Path(__file__).resolve().parents[2]
    pg = PostgresPersistenceAdapter(
        dsn=dsn,
        schema_path=repo_root / "configs" / "sql" / "postgres_schema.sql",
    )
    pg.initialize()
    try:
        now = "2026-11-30T12:00:00Z"
        case = ExpenseCase.create_new(
            expense_case_id="pg-case-1",
            case_code="EXP-PG-001",
            submitter_user_id="u-pg",
            purpose="Postgres test",
            description="SKIP LOCKED",
            now_iso=now,
        )
        ver = SubmissionVersion(
            submission_version_id="pg-ver-1",
            expense_case_id="pg-case-1",
            version_number=1,
            storage_key="PG/v1.jpg",
            mime_type="image/jpeg",
            file_size_bytes=512,
            image_sha256="9" * 64,
            image_dhash="1" * 16,
            sharpness_score=90.0,
            is_duplicate_warning=False,
            submitted_at=now,
        )
        job = Job(
            job_id="pg-job-1",
            job_type=JobType.RUN_EXTRACTION,
            expense_case_id="pg-case-1",
            submission_version_id="pg-ver-1",
            job_status=JobStatus.PENDING,
            attempt_count=0,
            max_attempts=3,
            available_at=now,
            locked_until=None,
            locked_by=None,
            last_error_code=None,
            last_error_message=None,
            created_at=now,
            updated_at=now,
        )
        pg.create_case_with_job(case, ver, job)
        claimed = pg.claim_next_job("pg-wrk", 30, now)
        assert claimed is not None
        assert claimed.job_id == "pg-job-1"
    finally:
        pg.close()
