"""End-to-end integration tests for FastAPI, Security, Worker, CLI DataOps/MLOps gates."""

import hashlib
import hmac
import io
import json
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


def test_http_api_security_worker_review_and_hmac_sync_end_to_end(tmp_path: Path) -> None:
    repo_root = Path(__file__).resolve().parents[2]
    tokens = {
        "sub-an-token": {"user_id": "an-001", "role": "SUBMITTER"},
        "sub-binh-token": {"user_id": "binh-002", "role": "SUBMITTER"},
        "rev-lan-token": {"user_id": "lan-rev", "role": "REVIEWER"},
    }
    hmac_secret = "integration-hmac-secret-key"
    env = {
        "APP_ENV": "dev",
        "API_AUTH_TOKENS_JSON": json.dumps(tokens),
        "N8N_WEBHOOK_SECRET": hmac_secret,
    }
    base_settings = SettingsLoader(root_dir=repo_root, env=env).load()
    isolated_db = base_settings.database.model_copy(
        update={"sqlite_path": tmp_path / "api_test.sqlite3"}
    )
    isolated_storage = base_settings.storage.model_copy(
        update={"root_dir": tmp_path / "receipt_files"}
    )
    isolated_sec = base_settings.security.model_copy(update={"require_n8n_hmac": True})
    settings = base_settings.model_copy(
        update={"database": isolated_db, "storage": isolated_storage, "security": isolated_sec}
    )

    fake_webhook = FakeAutomationWebhookAdapter()
    container = build_application_container(
        settings,
        role="api",
        pipeline_override=FakeExtractionPipelineAdapter(),
        webhook_override=fake_webhook,
    )

    with TestClient(container.http_app) as client:
        health = client.get("/health")
        assert health.status_code == 200
        assert health.json()["environment"] == "dev"

        unauth = client.get("/v1/cases")
        assert unauth.status_code == 401

        create_resp = client.post(
            "/v1/cases",
            headers={"Authorization": "Bearer sub-an-token"},
            data={"purpose": "Mua văn phòng phẩm", "description": "Giấy in họp nhóm"},
            files={"file": ("receipt.jpg", _sample_jpeg(), "image/jpeg")},
        )
        assert create_resp.status_code == 202
        created = create_resp.json()
        case_id = created["case"]["expense_case_id"]

        idor_resp = client.get(
            f"/v1/cases/{case_id}",
            headers={"Authorization": "Bearer sub-binh-token"},
        )
        assert idor_resp.status_code == 403

        container.worker_runner.run_once("test-worker")

        detail_resp = client.get(
            f"/v1/cases/{case_id}",
            headers={"Authorization": "Bearer rev-lan-token"},
        )
        assert detail_resp.status_code == 200
        detail = detail_resp.json()
        assert detail["case"]["processing_status"] == "READY_FOR_REVIEW"
        ver1_id = detail["versions"][0]["submission_version_id"]
        assert detail["extraction_runs"][ver1_id]["total_cost_normalized"] == 185000

        img_resp = client.get(
            f"/v1/cases/{case_id}/versions/1/image",
            headers={"Authorization": "Bearer rev-lan-token"},
        )
        assert img_resp.status_code == 200
        assert img_resp.headers["content-type"] == "image/jpeg"

        forbidden_review = client.post(
            f"/v1/cases/{case_id}/reviews",
            headers={"Authorization": "Bearer sub-an-token"},
            json={"submission_version_id": ver1_id, "decision_type": "APPROVE"},
        )
        assert forbidden_review.status_code == 403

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
        ).encode("utf-8")

        bad_sig_cb = client.post(
            "/v1/webhooks/n8n/sync-callback",
            content=cb_payload,
            headers={
                "Content-Type": "application/json",
                "X-ReceiptFlow-Signature": "sha256=deadbeef",
            },
        )
        assert bad_sig_cb.status_code == 401

        good_sig = (
            "sha256=" + hmac.new(hmac_secret.encode(), cb_payload, hashlib.sha256).hexdigest()
        )
        ok_cb = client.post(
            "/v1/webhooks/n8n/sync-callback",
            content=cb_payload,
            headers={
                "Content-Type": "application/json",
                "X-ReceiptFlow-Signature": good_sig,
            },
        )
        assert ok_cb.status_code == 200
        assert ok_cb.json()["sync_status"] == "SYNCED"

        metrics_resp = client.get("/metrics")
        assert metrics_resp.status_code == 200
        assert "receiptflow_extractions_total" in metrics_resp.text

        diag_resp = client.get("/ops/diagnostics")
        assert diag_resp.status_code == 200
        assert diag_resp.json()["diagnosis"]["severity"] == "HEALTHY"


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
