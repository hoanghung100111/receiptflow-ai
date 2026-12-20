"""End-to-end integration tests for Async FastAPI v2.0, RFC 9457, S3 SigV4, AuthZ, CLI gates."""

import hashlib
import hmac
import io
import json
import time
from pathlib import Path

from fastapi.testclient import TestClient
from PIL import Image, ImageDraw
from tests.fakes import FakeAutomationWebhookAdapter, FakeExtractionPipelineAdapter

from receiptflow.bootstrap import build_application_container, build_pipeline_adapter
from receiptflow.cli import main as cli_main
from receiptflow.config.loader import SettingsLoader
from receiptflow.operations import run_dataops_audit, run_golden_mlops_gate


def _sample_jpeg() -> bytes:
    img = Image.new("RGB", (600, 900), color=(255, 255, 255))
    draw = ImageDraw.Draw(img)
    draw.rectangle((30, 40, 520, 70), fill=(10, 10, 10))
    draw.rectangle((30, 120, 480, 150), fill=(10, 10, 10))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=90)
    return buf.getvalue()


def test_http_api_v2_rfc9457_presign_claim_cursor_and_antireplay_hmac_end_to_end(
    tmp_path: Path,
) -> None:
    repo_root = Path(__file__).resolve().parents[2]
    tokens = {
        "sub-an-token": {"user_id": "an-001", "role": "SUBMITTER"},
        "sub-binh-token": {"user_id": "binh-002", "role": "SUBMITTER"},
        "rev-lan-token": {"user_id": "lan-rev", "role": "REVIEWER"},
        "rev-minh-token": {"user_id": "minh-rev", "role": "REVIEWER"},
    }
    hmac_secret = "integration-hmac-secret-key"
    env = {
        "APP_ENV": "dev",
        "API_AUTH_TOKENS_JSON": json.dumps(tokens),
        "N8N_WEBHOOK_SECRET": hmac_secret,
        "S3_ENDPOINT_URL": "https://r2.example.com",
        "S3_BUCKET": "receiptflow-prod",
        "S3_ACCESS_KEY_ID": "AKIAEXAMPLE",
        "S3_SECRET_ACCESS_KEY": "SECRETKEYEXAMPLE",
    }
    base_settings = SettingsLoader(root_dir=repo_root, env=env).load()
    isolated_storage = base_settings.storage.model_copy(
        update={"root_dir": tmp_path / "receipt_files"}
    )
    isolated_sec = base_settings.security.model_copy(update={"require_n8n_hmac": True})
    settings = base_settings.model_copy(
        update={"storage": isolated_storage, "security": isolated_sec}
    )

    fake_webhook = FakeAutomationWebhookAdapter()
    container = build_application_container(
        settings,
        role="api",
        pipeline_override=FakeExtractionPipelineAdapter(),
        webhook_override=fake_webhook,
    )

    with TestClient(container.http_app) as client:
        assert client.get("/health/live").status_code == 200
        assert client.get("/health/ready").status_code == 200

        # RFC 9457 Problem Details on unauthorized call
        unauth = client.get("/v1/cases")
        assert unauth.status_code == 401
        assert unauth.headers["content-type"].startswith("application/problem+json")
        assert unauth.json()["error_code"] == "UNAUTHORIZED"

        # Presigned S3/R2 SigV4 PUT URL generation
        presign_resp = client.post(
            "/v1/uploads/presign",
            headers={"Authorization": "Bearer sub-an-token"},
            json={"filename": "bill.heic", "content_type": "image/heic", "file_size_bytes": 4096},
        )
        assert presign_resp.status_code == 200
        assert "X-Amz-Signature=" in presign_resp.json()["upload_url"]

        # Create ExpenseReport envelope
        rep_resp = client.post(
            "/v1/reports",
            headers={"Authorization": "Bearer sub-an-token"},
            json={"title": "Công tác Hà Nội T12", "advance_amount_vnd": 2000000},
        )
        assert rep_resp.status_code == 201
        report_id = rep_resp.json()["expense_report_id"]

        # Submit with Idempotency-Key
        create_resp = client.post(
            "/v1/cases",
            headers={"Authorization": "Bearer sub-an-token", "Idempotency-Key": "req-idem-1"},
            data={
                "purpose": "Mua văn phòng phẩm",
                "description": "Giấy in họp nhóm",
                "expense_report_id": report_id,
            },
            files={"file": ("receipt.jpg", _sample_jpeg(), "image/jpeg")},
        )
        assert create_resp.status_code == 202
        case_id = create_resp.json()["case"]["expense_case_id"]

        # Duplicate Idempotency-Key returns same case without creating a second one
        dup_resp = client.post(
            "/v1/cases",
            headers={"Authorization": "Bearer sub-an-token", "Idempotency-Key": "req-idem-1"},
            data={"purpose": "Mua văn phòng phẩm", "description": "Giấy in họp nhóm"},
            files={"file": ("receipt.jpg", _sample_jpeg(), "image/jpeg")},
        )
        assert dup_resp.status_code == 202
        assert dup_resp.json()["case"]["expense_case_id"] == case_id

        # IDOR protection
        idor_resp = client.get(
            f"/v1/cases/{case_id}", headers={"Authorization": "Bearer sub-binh-token"}
        )
        assert idor_resp.status_code == 403

        container.worker_runner.run_once("test-worker")

        # Soft-Lock Claim: rev-lan claims, rev-minh blocked with 409 Conflict
        claim_resp = client.post(
            f"/v1/cases/{case_id}/claim", headers={"Authorization": "Bearer rev-lan-token"}
        )
        assert claim_resp.status_code == 200
        assert claim_resp.json()["case"]["claimed_by_user_id"] == "lan-rev"

        conflict_claim = client.post(
            f"/v1/cases/{case_id}/claim", headers={"Authorization": "Bearer rev-minh-token"}
        )
        assert conflict_claim.status_code == 409

        detail = client.get(
            f"/v1/cases/{case_id}", headers={"Authorization": "Bearer rev-lan-token"}
        ).json()
        assert detail["case"]["processing_status"] == "READY_FOR_REVIEW"
        ver1_id = detail["versions"][0]["submission_version_id"]

        # Immutable cache header on version image
        img_resp = client.get(
            f"/v1/cases/{case_id}/versions/1/image",
            headers={"Authorization": "Bearer rev-lan-token"},
        )
        assert img_resp.status_code == 200
        assert "immutable" in img_resp.headers["cache-control"]

        # Approve by claiming reviewer
        approve_resp = client.post(
            f"/v1/cases/{case_id}/reviews",
            headers={"Authorization": "Bearer rev-lan-token"},
            json={
                "submission_version_id": ver1_id,
                "decision_type": "APPROVE",
                "seller": "Nhà sách Minh An",
                "timestamp": "2026-11-15T14:30:00",
                "total_cost": 185000,
                "currency": "VND",
            },
        )
        assert approve_resp.status_code == 200
        assert approve_resp.json()["case"]["processing_status"] == "APPROVED"

        container.worker_runner.run_once("test-worker")
        assert len(fake_webhook.dispatched) == 1
        idem_key = fake_webhook.dispatched[0].idempotency_key

        cb_payload = json.dumps(
            {
                "expense_case_id": case_id,
                "submission_version_id": ver1_id,
                "idempotency_key": idem_key,
                "succeeded": True,
                "external_row_ref": "Expenses!A5",
                "n8n_execution_id": "n8n-77",
            }
        ).encode()

        # Anti-replay rejects expired timestamp (>300s old)
        stale_ts = str(int(time.time()) - 900)
        stale_sig_v2 = (
            "sha256="
            + hmac.new(
                hmac_secret.encode(), f"{stale_ts}.".encode() + cb_payload, hashlib.sha256
            ).hexdigest()
        )
        replay_resp = client.post(
            "/v1/webhooks/n8n/sync-callback",
            content=cb_payload,
            headers={
                "Content-Type": "application/json",
                "X-ReceiptFlow-Timestamp": stale_ts,
                "X-ReceiptFlow-Signature-V2": stale_sig_v2,
            },
        )
        assert replay_resp.status_code == 401

        # Fresh timestamped HMAC-V2 succeeds
        fresh_ts = str(int(time.time()))
        fresh_sig_v2 = (
            "sha256="
            + hmac.new(
                hmac_secret.encode(), f"{fresh_ts}.".encode() + cb_payload, hashlib.sha256
            ).hexdigest()
        )
        ok_cb = client.post(
            "/v1/webhooks/n8n/sync-callback",
            content=cb_payload,
            headers={
                "Content-Type": "application/json",
                "X-ReceiptFlow-Timestamp": fresh_ts,
                "X-ReceiptFlow-Signature-V2": fresh_sig_v2,
            },
        )
        assert ok_cb.status_code == 200
        assert ok_cb.json()["sync_status"] == "SYNCED"

        # Real Prometheus metrics exposition
        metrics_resp = client.get("/metrics")
        assert metrics_resp.status_code == 200
        assert "receiptflow_extractions_total" in metrics_resp.text


def test_dataops_audit_and_mlops_promotion_gate_operations_pass() -> None:
    repo_root = Path(__file__).resolve().parents[2]
    settings = SettingsLoader(root_dir=repo_root, env={"APP_ENV": "dev"}).load()

    audit = run_dataops_audit(settings)
    assert audit["total_records"] >= 6
    assert audit["source_counts"]["icdar2019_sroie"] == 20

    verdict = run_golden_mlops_gate(settings)
    assert verdict["decision"] == "PROMOTE"
    assert verdict["metrics"]["total_cost_exact_match"] == 1.0

    assert build_pipeline_adapter(settings, "A_paddle_vl_llm").pipeline_code == "A_paddle_vl_llm"
    assert build_pipeline_adapter(settings, "B_direct_vlm").pipeline_code == "B_direct_vlm"
    assert (
        build_pipeline_adapter(settings, "C_unlimited_ocr_llm").pipeline_code
        == "C_unlimited_ocr_llm"
    )
    assert cli_main(["dataops-audit"]) == 0
    assert cli_main(["mlops-gate"]) == 0
    assert cli_main(["worker", "--once"]) == 0
