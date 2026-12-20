"""TDD verification for Portal 3 ADMIN-only Enterprise Master Data CRUD endpoints."""

from pathlib import Path

from fastapi.testclient import TestClient

from receiptflow.bootstrap import build_application_container
from receiptflow.config.loader import SettingsLoader

ADMIN_HDR = {"Authorization": "Bearer dev-admin-token"}
REVIEWER_HDR = {"Authorization": "Bearer dev-reviewer-token"}
SUBMITTER_HDR = {"Authorization": "Bearer dev-submitter-token"}


def _build_client(tmp_path: Path) -> TestClient:
    settings = SettingsLoader(
        env={
            "APP_ENV": "dev",
            "SERVICE_ROLE": "api",
            "N8N_WEBHOOK_SECRET": "test-hmac-secret-32-bytes-minimum",
        }
    ).load()
    settings = settings.model_copy(
        update={"storage": settings.storage.model_copy(update={"root_dir": tmp_path / "receipts"})}
    )
    container = build_application_container(settings)
    return TestClient(container.http_app)


def test_master_data_crud_enforces_admin_only_rbac(tmp_path: Path) -> None:
    """Non-admin roles (SUBMITTER, REVIEWER) must receive 403 on all Master Data routes."""
    with _build_client(tmp_path) as client:
        for hdr in (SUBMITTER_HDR, REVIEWER_HDR):
            assert client.get("/v1/admin/departments", headers=hdr).status_code == 403
            assert client.get("/v1/admin/users", headers=hdr).status_code == 403
            assert client.get("/v1/admin/policies", headers=hdr).status_code == 403


def test_master_data_department_user_and_policy_upsert_roundtrip(tmp_path: Path) -> None:
    """ADMIN actor can list defaults and upsert departments, users, and approval policies."""
    with _build_client(tmp_path) as client:
        depts = client.get("/v1/admin/departments", headers=ADMIN_HDR)
        assert depts.status_code == 200
        assert len(depts.json()["items"]) >= 2

        created_dept = client.post(
            "/v1/admin/departments",
            headers=ADMIN_HDR,
            json={
                "department_code": "mkt",
                "department_name": "Growth Marketing",
                "monthly_budget_vnd": "90000000",
            },
        )
        assert created_dept.status_code == 200
        dept_id = created_dept.json()["department_id"]
        assert created_dept.json()["department_code"] == "MKT"

        created_user = client.post(
            "/v1/admin/users",
            headers=ADMIN_HDR,
            json={
                "email": "CFO@Company.COM",
                "full_name": "Chief Financial Officer",
                "role": "REVIEWER",
                "approval_limit_vnd": "2000000000",
                "department_id": dept_id,
            },
        )
        assert created_user.status_code == 200
        assert created_user.json()["email"] == "cfo@company.com"

        created_policy = client.post(
            "/v1/admin/policies",
            headers=ADMIN_HDR,
            json={
                "department_id": dept_id,
                "category_code": "travel",
                "min_amount_vnd": "0",
                "max_amount_vnd": "10000000",
                "required_tier": 2,
                "auto_approve_allowed": False,
                "sla_hours": 12,
            },
        )
        assert created_policy.status_code == 200
        assert created_policy.json()["category_code"] == "TRAVEL"
        assert created_policy.json()["required_tier"] == 2
