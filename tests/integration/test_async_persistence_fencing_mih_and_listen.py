"""Contract tests for AsyncInMemoryPersistenceAdapter plus PostgreSQL 16 MIH, Fencing, Cursor."""

import os
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from receiptflow.adapters.outbound.persistence.async_memory_repository import (
    AsyncInMemoryPersistenceAdapter,
)
from receiptflow.adapters.outbound.persistence.async_postgres_repository import (
    AsyncPostgresPersistenceAdapter,
)
from receiptflow.domain.entities import (
    AuditEvent,
    ExpenseCase,
    ExpenseReport,
    ExtractionRun,
    Job,
    SubmissionVersion,
)
from receiptflow.domain.enums import (
    ExtractionRunStatus,
    JobStatus,
    JobType,
)
from receiptflow.domain.identifiers import generate_uuid7


async def _verify_v2_repository_contract(repo: Any) -> None:
    await repo.initialize()
    assert await repo.ping_ready() is True

    submitter_id = generate_uuid7()
    report_id = generate_uuid7()
    now = "2026-12-20T09:00:00Z"

    await repo.create_expense_report(
        ExpenseReport(
            expense_report_id=report_id,
            report_code=f"REP-{report_id[-8:]}",
            submitter_user_id=submitter_id,
            title="Công tác TP.HCM T12",
            advance_amount_vnd=Decimal("5000000"),
            report_status="OPEN",
            created_at=now,
            updated_at=now,
        )
    )
    reports = await repo.list_expense_reports(submitter_user_id=submitter_id)
    assert len(reports) == 1

    # Case 1 with base dHash
    case1_id = generate_uuid7()
    ver1_id = generate_uuid7()
    job1_id = generate_uuid7()
    base_dhash = "a7f4b2c1902348fe"

    case1 = ExpenseCase.create_new(
        expense_case_id=case1_id,
        case_code=f"EXP-{case1_id[-8:]}",
        submitter_user_id=submitter_id,
        purpose="Khách sạn",
        description="Đêm 1",
        now_iso=now,
        expense_report_id=report_id,
        idempotency_key=f"idem-{case1_id}",
    )
    ver1 = SubmissionVersion(
        submission_version_id=ver1_id,
        expense_case_id=case1_id,
        version_number=1,
        storage_key=f"{case1_id}/v1.jpg",
        mime_type="image/jpeg",
        file_size_bytes=4096,
        image_sha256="1" * 64,
        image_dhash=base_dhash,
        sharpness_score=88.0,
        is_duplicate_warning=False,
        submitted_at=now,
    )
    job1 = Job(
        job_id=job1_id,
        job_type=JobType.RUN_EXTRACTION,
        expense_case_id=case1_id,
        submission_version_id=ver1_id,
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
    audit1 = AuditEvent(
        audit_event_id=generate_uuid7(),
        expense_case_id=case1_id,
        actor_user_id=submitter_id,
        actor_role="SUBMITTER",
        action_name="CASE_SUBMITTED",
        metadata={"version": 1},
        occurred_at=now,
    )
    await repo.create_case_with_job(case1, ver1, job1, audit_event=audit1)

    idem_hit = await repo.get_case_by_idempotency_key(submitter_id, f"idem-{case1_id}")
    assert idem_hit is not None and idem_hit.case.expense_case_id == case1_id

    # Worker 1 claims Job 1 (lease_epoch = 1), saves OCR checkpoint, then lease expires!
    bundle_w1 = await repo.claim_next_job_bundle("wrk-1", lease_seconds=30, now_iso=now)
    assert bundle_w1 is not None
    assert bundle_w1.job.lease_epoch == 1
    saved_ckpt = await repo.save_job_checkpoint(
        job1_id, "wrk-1", 1, {"ocr_done": True, "lines": 12}, lease_seconds=30
    )
    assert saved_ckpt is True

    # Worker 2 reaps expired job 60s later -> lease_epoch increments to 2 & inherits OCR checkpoint!
    bundle_w2 = await repo.claim_next_job_bundle(
        "wrk-2", lease_seconds=60, now_iso="2026-12-20T09:02:00Z"
    )
    assert bundle_w2 is not None
    assert bundle_w2.job.lease_epoch == 2
    assert bundle_w2.job.checkpoint is not None and bundle_w2.job.checkpoint["ocr_done"] is True

    # Zombie Worker 1 wakes up late attempting ExtractionRun write with stale lease_epoch=1!
    stale_run = ExtractionRun(
        extraction_run_id=generate_uuid7(),
        submission_version_id=ver1_id,
        pipeline_code="A_paddle_vl_llm",
        ocr_model_version="paddle",
        llm_model_version="gemini",
        prompt_sha256="a" * 64,
        config_sha256="b" * 64,
        spatial_text="[L01] HOTEL SAIGON",
        seller_raw="HOTEL SAIGON",
        seller_normalized="HOTEL SAIGON",
        seller_address_raw="Q1",
        seller_address_normalized="Q1",
        timestamp_raw="2026-12-20",
        timestamp_normalized="2026-12-20",
        total_cost_raw="950000",
        total_cost_normalized=Decimal("950000"),
        currency="VND",
        evidence_map={},
        risk_flags=(),
        ocr_latency_ms=100.0,
        llm_latency_ms=150.0,
        total_latency_ms=250.0,
        estimated_cost_usd=0.0002,
        run_status=ExtractionRunStatus.SUCCEEDED,
        error_code=None,
        created_at="2026-12-20T09:02:05Z",
        seller_tax_id="0309998887",
        invoice_number="1C26-0099",
    )
    ready_case = bundle_w2.case.mark_ready_for_review("2026-12-20T09:02:05Z")
    zombie_won = await repo.save_extraction_outcome(ready_case, stale_run, bundle_w1.job)
    assert zombie_won is False

    # Active Worker 2 with valid lease_epoch=2 succeeds cleanly!
    valid_won = await repo.save_extraction_outcome(ready_case, stale_run, bundle_w2.job)
    assert valid_won is True

    # Layer-2 Visual Duplicate Check via 4-bucket MIH (2 bits flipped -> Hamming = 2 <= 5)
    near_dhash = f"{int(base_dhash, 16) ^ (1 << 60) ^ (1 << 5):016x}"
    other_case_id = generate_uuid7()
    vis_dup = await repo.find_visual_duplicate_dhash(
        near_dhash, max_hamming=5, exclude_case_id=other_case_id
    )
    assert vis_dup is not None and vis_dup.submission_version_id == ver1_id

    # Layer-3 Semantic Duplicate Check (matching seller + date + total, and MST + InvoiceNo)
    assert (
        await repo.has_semantic_duplicate(
            expense_case_id=other_case_id,
            seller_normalized="hotel saigon",
            receipt_date_iso="2026-12-20",
            total_cost=Decimal("950000"),
        )
        is True
    )
    assert (
        await repo.has_semantic_duplicate(
            expense_case_id=other_case_id,
            seller_normalized=None,
            receipt_date_iso=None,
            total_cost=None,
            seller_tax_id="0309998887",
            invoice_number="1C26-0099",
        )
        is True
    )

    # Keyset Cursor Pagination across 2 cases
    case2_id = generate_uuid7()
    case2 = ExpenseCase.create_new(
        expense_case_id=case2_id,
        case_code=f"EXP-{case2_id[-8:]}",
        submitter_user_id=submitter_id,
        purpose="Taxi",
        description="Sân bay",
        now_iso="2026-12-20T09:10:00Z",
        expense_report_id=report_id,
    )
    ver2 = SubmissionVersion(
        submission_version_id=generate_uuid7(),
        expense_case_id=case2_id,
        version_number=1,
        storage_key=f"{case2_id}/v1.jpg",
        mime_type="image/jpeg",
        file_size_bytes=1024,
        image_sha256="2" * 64,
        image_dhash="0000000000000001",
        sharpness_score=90.0,
        is_duplicate_warning=False,
        submitted_at="2026-12-20T09:10:00Z",
    )
    job2 = Job(
        job_id=generate_uuid7(),
        job_type=JobType.RUN_EXTRACTION,
        expense_case_id=case2_id,
        submission_version_id=ver2.submission_version_id,
        job_status=JobStatus.PENDING,
        attempt_count=0,
        max_attempts=3,
        available_at="2026-12-20T09:10:00Z",
        locked_until=None,
        locked_by=None,
        last_error_code=None,
        last_error_message=None,
        created_at="2026-12-20T09:10:00Z",
        updated_at="2026-12-20T09:10:00Z",
    )
    await repo.create_case_with_job(case2, ver2, job2)

    page1 = await repo.list_cases_page(submitter_user_id=submitter_id, limit=1)
    assert len(page1.items) == 1
    assert page1.items[0].expense_case_id == case2_id
    assert page1.next_cursor is not None

    page2 = await repo.list_cases_page(
        submitter_user_id=submitter_id, cursor=page1.next_cursor, limit=1
    )
    assert len(page2.items) == 1
    assert page2.items[0].expense_case_id == case1_id

    # Single-query / single-pass spend summary aggregation (zero N+1)
    summary = await repo.get_spend_summary()
    assert summary["total_cases"] >= 2
    assert isinstance(summary["category_totals_vnd"], dict)


@pytest.mark.asyncio
async def test_in_memory_async_repository_satisfies_v2_fencing_mih_and_cursor_contract() -> None:
    repo = AsyncInMemoryPersistenceAdapter()
    await _verify_v2_repository_contract(repo)
    await repo.close()


@pytest.mark.skipif(
    not os.environ.get("TEST_POSTGRES_URL"),
    reason="TEST_POSTGRES_URL not configured locally (runs against postgres:16-alpine in CI)",
)
@pytest.mark.asyncio
async def test_postgres16_async_repository_satisfies_v2_fencing_mih_and_cursor_contract() -> None:
    import psycopg

    repo_root = Path(__file__).resolve().parents[2]
    dsn = os.environ["TEST_POSTGRES_URL"]
    pg = AsyncPostgresPersistenceAdapter(
        dsn=dsn,
        direct_dsn=dsn,
        migrations_dir=repo_root / "migrations",
    )
    try:
        await _verify_v2_repository_contract(pg)

        # Verify Double-Entry Zero-Sum Deferred Trigger on live PostgreSQL 16
        acct_exp = generate_uuid7()
        acct_bud = generate_uuid7()
        j_ok = generate_uuid7()
        j_bad = generate_uuid7()
        async with pg._pool.connection() as conn:
            async with conn.transaction(), conn.cursor() as cur:
                await cur.execute(
                    "INSERT INTO ledger_account "
                    "(account_id, account_code, account_name, account_type) "
                    "VALUES (%s, %s, 'Expense', 'EXPENSE'), (%s, %s, 'Budget', 'BUDGET')",
                    (acct_exp, f"EXP-{acct_exp[-6:]}", acct_bud, f"BUD-{acct_bud[-6:]}"),
                )
                await cur.execute(
                    "INSERT INTO ledger_journal (journal_id, idempotency_key, description) "
                    "VALUES (%s, %s, 'Balanced test')",
                    (j_ok, f"idem-ok-{j_ok[-6:]}"),
                )
                await cur.execute(
                    "INSERT INTO ledger_entry "
                    "(entry_id, journal_id, account_id, debit_vnd, credit_vnd) "
                    "VALUES (%s, %s, %s, 185000.00, 0), (%s, %s, %s, 0, 185000.00)",
                    (generate_uuid7(), j_ok, acct_exp, generate_uuid7(), j_ok, acct_bud),
                )

            with pytest.raises(psycopg.errors.RaiseException, match="zero-sum"):
                async with conn.transaction(), conn.cursor() as cur:
                    await cur.execute(
                        "INSERT INTO ledger_journal (journal_id, idempotency_key, description) "
                        "VALUES (%s, %s, 'Unbalanced test')",
                        (j_bad, f"idem-bad-{j_bad[-6:]}"),
                    )
                    await cur.execute(
                        "INSERT INTO ledger_entry "
                        "(entry_id, journal_id, account_id, debit_vnd, credit_vnd) "
                        "VALUES (%s, %s, %s, 185000.00, 0), (%s, %s, %s, 0, 100000.00)",
                        (generate_uuid7(), j_bad, acct_exp, generate_uuid7(), j_bad, acct_bud),
                    )

            async with conn.cursor() as cur:
                xid_row = await (
                    await cur.execute("SELECT xid_age FROM v_dba_xid_wraparound_risk")
                ).fetchone()
                assert xid_row is not None and int(xid_row["xid_age"]) >= 0
                bloat_rows = await (
                    await cur.execute("SELECT table_name FROM v_dba_table_bloat_and_vacuum LIMIT 5")
                ).fetchall()
                assert isinstance(bloat_rows, list)
                idx_rows = await (
                    await cur.execute("SELECT index_name FROM v_dba_index_usage LIMIT 5")
                ).fetchall()
                assert isinstance(idx_rows, list)
    finally:
        await pg.close()
