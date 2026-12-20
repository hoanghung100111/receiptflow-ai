"""Integration tests verifying 3-portal RBAC boundaries, spend analytics, and admin APIs."""

import io
from pathlib import Path

from fastapi.testclient import TestClient
from PIL import Image, ImageDraw
from tests.fakes import FakeAutomationWebhookAdapter, FakeExtractionPipelineAdapter

from receiptflow.bootstrap import build_application_container
from receiptflow.config.loader import SettingsLoader


def _sample_jpeg() -> bytes:
    img = Image.new("RGB", (320, 220), color=(250, 250, 250))
    draw = ImageDraw.Draw(img)
    draw.rectangle((12, 12, 308, 208), outline=(25, 25, 25), width=2)
    draw.text((28, 44), "RECEIPTFLOW TEST 185000", fill=(10, 10, 10))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=92)
    return buf.getvalue()


def test_three_portal_rbac_analytics_and_admin_control_plane(tmp_path: Path) -> None:
    settings = SettingsLoader(env={"APP_ENV": "dev", "DB_BACKEND": "memory"}).load()
    settings = settings.model_copy(
        update={"storage": settings.storage.model_copy(update={"root_dir": tmp_path / "receipts"})}
    )
    container = build_application_container(
        settings,
        role="api",
        pipeline_override=FakeExtractionPipelineAdapter(),
        webhook_override=FakeAutomationWebhookAdapter(),
    )

    sub_h = {"Authorization": "Bearer dev-submitter-token"}
    rev_h = {"Authorization": "Bearer dev-reviewer-token"}
    adm_h = {"Authorization": "Bearer dev-admin-token"}

    with TestClient(container.http_app) as client:
        assert client.get("/v1/auth/me", headers=sub_h).json()["allowed_portals"] == ["employee"]
        assert client.get("/v1/auth/me", headers=rev_h).json()["allowed_portals"] == [
            "employee",
            "finance",
        ]
        assert client.get("/v1/auth/me", headers=adm_h).json()["allowed_portals"] == [
            "employee",
            "finance",
            "admin",
        ]

        assert client.get("/v1/analytics/spend-summary", headers=sub_h).status_code == 403
        assert client.get("/v1/admin/overview", headers=sub_h).status_code == 403
        assert client.get("/v1/admin/overview", headers=rev_h).status_code == 403
        assert client.get("/v1/admin/jobs", headers=rev_h).status_code == 403
        assert client.get("/v1/admin/outbox", headers=rev_h).status_code == 403
        assert client.post("/v1/admin/workers/drain", headers=rev_h).status_code == 403

        upload = client.post(
            "/v1/cases",
            headers=sub_h,
            data={"purpose": "Mua văn phòng phẩm", "category_code": "OFFICE"},
            files={"file": ("r.jpg", _sample_jpeg(), "image/jpeg")},
        )
        assert upload.status_code == 202
        case_id = upload.json()["case"]["expense_case_id"]
        ver_id = upload.json()["versions"][0]["submission_version_id"]

        drain = client.post("/v1/admin/workers/drain", headers=adm_h)
        assert drain.status_code == 200
        assert drain.json()["extracted"] is True

        approve = client.post(
            f"/v1/cases/{case_id}/reviews",
            headers=rev_h,
            json={"submission_version_id": ver_id, "decision_type": "APPROVE"},
        )
        assert approve.status_code == 200

        drain2 = client.post("/v1/admin/workers/drain", headers=adm_h)
        assert drain2.status_code == 200
        assert drain2.json()["outbox_dispatched"] == 1

        analytics = client.get("/v1/analytics/spend-summary", headers=rev_h)
        assert analytics.status_code == 200
        body = analytics.json()
        assert body["total_cases"] == 1
        assert body["total_approved_vnd"] == "185000.00"
        assert "OFFICE" in body["category_totals_vnd"]

        overview = client.get("/v1/admin/overview", headers=adm_h)
        assert overview.status_code == 200
        assert overview.json()["queues"]["jobs"]["SUCCEEDED"] == 1
        assert overview.json()["queues"]["outbox"]["DISPATCHED"] == 1
        assert len(client.get("/v1/admin/jobs", headers=adm_h).json()["items"]) == 1
        assert len(client.get("/v1/admin/outbox", headers=adm_h).json()["items"]) == 1

        audit_res = client.get(f"/v1/cases/{case_id}/audit", headers=rev_h)
        assert audit_res.status_code == 200
        assert len(audit_res.json()["items"]) >= 2

        dba_res = client.get("/v1/admin/dba-health", headers=adm_h)
        assert dba_res.status_code == 200
        assert dba_res.json()["backend"] == "memory"

        tk_res = client.post("/v1/events/ticket", headers=adm_h)
        assert tk_res.status_code == 200
        sse_res = client.get(f"/v1/events/stream?ticket={tk_res.json()['ticket']}&once=true")
        assert sse_res.status_code == 200
        assert "event: summary" in sse_res.text

        root_html = client.get("/")
        assert root_html.status_code == 200
        assert "html" in root_html.headers.get("content-type", "")
        if (Path(__file__).resolve().parents[2] / "frontend" / "dist" / "index.html").is_file():
            assert client.get("/finance").status_code == 200
            assert client.get("/admin").status_code == 200
