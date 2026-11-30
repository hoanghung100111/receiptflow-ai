"""Integration tests for SQLite persistence, local receipt image storage, manifest loader."""

import io
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from receiptflow.adapters.outbound.persistence.sqlite_repository import SqlitePersistenceAdapter
from receiptflow.adapters.outbound.storage.jsonl_manifest_loader import JsonlDatasetManifestAdapter
from receiptflow.adapters.outbound.storage.local_receipt_storage import LocalReceiptStorageAdapter
from receiptflow.domain.entities import (
    ExpenseCase,
    ExtractionRun,
    Job,
    OutboxEvent,
    ReviewDecision,
    SubmissionVersion,
    SyncRecord,
)
from receiptflow.domain.enums import (
    DecisionType,
    ExtractionRunStatus,
    JobStatus,
    JobType,
    OutboxEventType,
    OutboxStatus,
    RiskFlag,
    SyncStatus,
)
from receiptflow.domain.exceptions import ValidationDomainError


def _make_jpeg_bytes(width: int = 800, height: int = 1800) -> bytes:
    img = Image.new("RGB", (width, height), color=(255, 255, 255))
    draw = ImageDraw.Draw(img)
    for y in range(60, height - 60, 80):
        draw.rectangle((40, y, width - 40, y + 18), fill=(20, 20, 20))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=92)
    return buf.getvalue()


def test_local_receipt_storage_validates_magic_bytes_and_resizes_long_side(tmp_path: Path) -> None:
    storage = LocalReceiptStorageAdapter(
        root_dir=tmp_path / "receipts",
        max_image_side_px=1200,
        jpeg_quality=85,
        max_upload_bytes=5_000_000,
        allowed_mime_types=("image/jpeg", "image/png", "image/webp"),
    )

    with pytest.raises(ValidationDomainError, match="magic bytes"):
        storage.store_receipt(
            b"not-an-image-payload",
            "image/jpeg",
            case_code="EXP-01",
            version_number=1,
        )

    raw_jpeg = _make_jpeg_bytes(900, 2400)
    stored = storage.store_receipt(
        raw_jpeg,
        "image/jpeg",
        case_code="EXP-01",
        version_number=1,
    )
    assert len(stored.image_sha256) == 64
    assert stored.sharpness_score > 0.0

    persisted_bytes, mime = storage.read_receipt_bytes(stored.storage_key)
    assert mime == "image/jpeg"
    with Image.open(io.BytesIO(persisted_bytes)) as reloaded:
        assert max(reloaded.size) <= 1200


def test_sqlite_repository_atomic_lifecycle_lease_reaping_and_idempotent_sync(
    tmp_path: Path,
) -> None:
    repo_root = Path(__file__).resolve().parents[2]
    schema_path = repo_root / "configs" / "sql" / "sqlite_schema.sql"
    adapter = SqlitePersistenceAdapter(
        db_path=tmp_path / "test_rf.sqlite3",
        schema_path=schema_path,
        timeout_seconds=5.0,
    )
    adapter.initialize()

    now = "2026-11-30T10:00:00Z"
    case = ExpenseCase.create_new(
        expense_case_id="c-100",
        case_code="EXP-20261130-0100",
        submitter_user_id="sub-1",
        purpose="Tiếp khách",
        description="Cà phê",
        now_iso=now,
    )
    ver = SubmissionVersion(
        submission_version_id="v-100",
        expense_case_id="c-100",
        version_number=1,
        storage_key="EXP-0100/v1.jpg",
        mime_type="image/jpeg",
        file_size_bytes=2048,
        image_sha256="f" * 64,
        image_dhash="a" * 16,
        sharpness_score=75.5,
        is_duplicate_warning=False,
        submitted_at=now,
    )
    job = Job(
        job_id="j-100",
        job_type=JobType.RUN_EXTRACTION,
        expense_case_id="c-100",
        submission_version_id="v-100",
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
    adapter.create_case_with_job(case, ver, job)
    assert adapter.find_version_by_sha256("f" * 64) is not None

    claimed = adapter.claim_next_job("worker-a", lease_seconds=30, now_iso=now)
    assert claimed is not None
    assert claimed.attempt_count == 1
    assert adapter.claim_next_job("worker-b", lease_seconds=30, now_iso=now) is None

    reaped = adapter.claim_next_job("worker-b", lease_seconds=30, now_iso="2026-11-30T10:01:00Z")
    assert reaped is not None
    assert reaped.attempt_count == 2

    extracting = adapter.mark_case_extracting("c-100", "2026-11-30T10:01:01Z")
    ready = extracting.mark_ready_for_review("2026-11-30T10:01:03Z")
    run = ExtractionRun(
        extraction_run_id="r-100",
        submission_version_id="v-100",
        pipeline_code="A_paddle_vl_llm",
        ocr_model_version="PaddleOCR-VL-1.6",
        llm_model_version="gemini-2.5-flash",
        prompt_sha256="1" * 64,
        config_sha256="2" * 64,
        spatial_text="[L01] HIGHLANDS COFFEE\n[L02] Tổng cộng: 109.000đ",
        seller_raw="HIGHLANDS COFFEE",
        seller_normalized="HIGHLANDS COFFEE",
        seller_address_raw=None,
        seller_address_normalized=None,
        timestamp_raw="19/11/2026",
        timestamp_normalized="2026-11-19",
        total_cost_raw="109.000đ",
        total_cost_normalized=109000,
        currency="VND",
        evidence_map={"total_cost": [{"line_id": "L02", "text": "Tổng cộng: 109.000đ"}]},
        risk_flags=(RiskFlag.MISSING_SELLER,),
        ocr_latency_ms=300.0,
        llm_latency_ms=450.0,
        total_latency_ms=750.0,
        estimated_cost_usd=0.0002,
        run_status=ExtractionRunStatus.SUCCEEDED,
        error_code=None,
        created_at="2026-11-30T10:01:03Z",
    )
    adapter.save_extraction_outcome(ready, run, "j-100")

    approved = ready.apply_review_decision(DecisionType.APPROVE, "2026-11-30T10:02:00Z")
    decision = ReviewDecision(
        review_decision_id="d-100",
        submission_version_id="v-100",
        reviewer_user_id="rev-1",
        decision_type=DecisionType.APPROVE,
        seller="HIGHLANDS COFFEE",
        seller_address="HN",
        timestamp="2026-11-19",
        total_cost=109000,
        currency="VND",
        edited_fields=(),
        change_request_message=None,
        decided_at="2026-11-30T10:02:00Z",
    )
    outbox_ev = OutboxEvent(
        outbox_event_id="ob-100",
        event_type=OutboxEventType.CASE_APPROVED_FOR_SYNC,
        expense_case_id="c-100",
        submission_version_id="v-100",
        idempotency_key="sheets_sync:c-100:v1",
        payload={"expense_case_id": "c-100", "total_cost": 109000},
        event_status=OutboxStatus.PENDING,
        attempt_count=0,
        max_attempts=5,
        available_at="2026-11-30T10:02:00Z",
        locked_until=None,
        last_error=None,
        created_at="2026-11-30T10:02:00Z",
        dispatched_at=None,
    )
    adapter.save_review_with_outbox(approved, decision, outbox_ev)

    pending_events = adapter.claim_pending_events(10, 30, "2026-11-30T10:02:01Z")
    assert len(pending_events) == 1
    adapter.mark_dispatched("ob-100", "2026-11-30T10:02:02Z")

    synced_case = approved.apply_sync_outcome(SyncStatus.SYNCED, "2026-11-30T10:02:05Z")
    sync_rec = SyncRecord(
        sync_record_id="sr-100",
        expense_case_id="c-100",
        submission_version_id="v-100",
        idempotency_key="sheets_sync:c-100:v1",
        target_system="GOOGLE_SHEETS",
        external_row_ref="Sheet1!A2",
        sync_status=SyncStatus.SYNCED,
        n8n_execution_id="exec-1",
        error_detail=None,
        synced_at="2026-11-30T10:02:05Z",
    )
    adapter.save_sync_callback(synced_case, sync_rec)
    adapter.save_sync_callback(synced_case, sync_rec)

    snap = adapter.get_case_snapshot("c-100")
    assert snap is not None
    assert snap.case.sync_status == SyncStatus.SYNCED
    assert len(snap.sync_records) == 1


def test_jsonl_manifest_loader_reads_governed_manifest() -> None:
    repo_root = Path(__file__).resolve().parents[2]
    loader = JsonlDatasetManifestAdapter(
        manifest_path=repo_root / "data" / "manifests" / "mc_ocr_manifest.jsonl",
        dataset_root=repo_root / "data",
    )
    records, digest = loader.load_manifest()
    assert len(records) == 6
    assert len(digest) == 64
    img_bytes, mime = loader.read_sample_image(records[0])
    assert len(img_bytes) > 100
    assert mime == "image/jpeg"
