"""ADMIN-only FastAPI router for Enterprise Master Data CRUD (Departments, Users, Policies)."""

import uuid
from decimal import Decimal
from typing import Annotated, Any

from fastapi import APIRouter, Header
from pydantic import BaseModel, ConfigDict, Field

from receiptflow.domain.enums import UserRole
from receiptflow.domain.exceptions import AuthorizationError, ResourceNotFoundError
from receiptflow.domain.master_data import (
    ApprovalPolicyRecord,
    AppUserRecord,
    Department,
)
from receiptflow.ports.async_repositories import AsyncOutboxRepositoryPort
from receiptflow.ports.master_data import AsyncMasterDataRepositoryPort
from receiptflow.ports.security import AuthenticatorPort


class DepartmentUpsertRequest(BaseModel):
    """Payload to create or update an enterprise department budget."""

    model_config = ConfigDict(extra="forbid")
    department_code: str = Field(min_length=2, max_length=32)
    department_name: str = Field(min_length=2, max_length=128)
    monthly_budget_vnd: Decimal = Field(ge=Decimal("0"))
    is_active: bool = True


class UserUpsertRequest(BaseModel):
    """Payload to create or update an enterprise directory user."""

    model_config = ConfigDict(extra="forbid")
    email: str = Field(min_length=5, max_length=255)
    full_name: str = Field(min_length=2, max_length=128)
    role: UserRole = UserRole.SUBMITTER
    approval_limit_vnd: Decimal = Field(default=Decimal("0"), ge=Decimal("0"))
    department_id: str | None = None
    manager_user_id: str | None = None
    is_active: bool = True


class ApprovalPolicyUpsertRequest(BaseModel):
    """Payload to create or update a department/category approval policy."""

    model_config = ConfigDict(extra="forbid")
    policy_id: str | None = None
    department_id: str | None = None
    category_code: str = Field(default="GENERAL", min_length=2, max_length=64)
    min_amount_vnd: Decimal = Field(default=Decimal("0"), ge=Decimal("0"))
    max_amount_vnd: Decimal | None = Field(default=None, ge=Decimal("0"))
    required_tier: int = Field(default=1, ge=1, le=2)
    auto_approve_allowed: bool = False
    sla_hours: int = Field(default=24, ge=1, le=720)
    is_active: bool = True


def _require_admin(authenticator: AuthenticatorPort, authorization: str | None) -> None:
    actor = authenticator.authenticate_bearer(authorization)
    if actor.role != UserRole.ADMIN:
        raise AuthorizationError("Enterprise Master Data CRUD requires ADMIN role")


def _dept_dto(d: Department) -> dict[str, Any]:
    return {
        "department_id": d.department_id,
        "department_code": d.department_code,
        "department_name": d.department_name,
        "monthly_budget_vnd": str(d.monthly_budget_vnd),
        "is_active": d.is_active,
        "created_at": d.created_at,
        "updated_at": d.updated_at,
    }


def _user_dto(u: AppUserRecord) -> dict[str, Any]:
    return {
        "user_id": u.user_id,
        "email": u.email,
        "full_name": u.full_name,
        "role": u.role.value,
        "approval_limit_vnd": str(u.approval_limit_vnd),
        "department_id": u.department_id,
        "manager_user_id": u.manager_user_id,
        "is_active": u.is_active,
        "created_at": u.created_at,
        "updated_at": u.updated_at,
    }


def _policy_dto(p: ApprovalPolicyRecord) -> dict[str, Any]:
    return {
        "policy_id": p.policy_id,
        "department_id": p.department_id,
        "category_code": p.category_code,
        "min_amount_vnd": str(p.min_amount_vnd),
        "max_amount_vnd": str(p.max_amount_vnd) if p.max_amount_vnd is not None else None,
        "required_tier": p.required_tier,
        "auto_approve_allowed": p.auto_approve_allowed,
        "sla_hours": p.sla_hours,
        "is_active": p.is_active,
        "created_at": p.created_at,
        "updated_at": p.updated_at,
    }


def build_master_data_router(
    *,
    authenticator: AuthenticatorPort,
    master_data_repo: AsyncMasterDataRepositoryPort,
    outbox_repo: AsyncOutboxRepositoryPort | None = None,
) -> APIRouter:
    """Create ADMIN-only router serving /v1/admin/departments, /users, /policies."""
    router = APIRouter(prefix="/v1/admin", tags=["portal-admin-master-data"])

    @router.get("/departments")
    async def list_departments(
        authorization: Annotated[str | None, Header()] = None,
    ) -> dict[str, Any]:
        _require_admin(authenticator, authorization)
        return {"items": [_dept_dto(d) for d in await master_data_repo.list_departments()]}

    @router.post("/departments")
    async def upsert_department(
        body: DepartmentUpsertRequest,
        authorization: Annotated[str | None, Header()] = None,
    ) -> dict[str, Any]:
        _require_admin(authenticator, authorization)
        saved = await master_data_repo.upsert_department(
            Department(
                department_id=str(uuid.uuid4()),
                department_code=body.department_code.strip().upper(),
                department_name=body.department_name.strip(),
                monthly_budget_vnd=body.monthly_budget_vnd,
                is_active=body.is_active,
            )
        )
        return _dept_dto(saved)

    @router.get("/users")
    async def list_users(
        authorization: Annotated[str | None, Header()] = None,
    ) -> dict[str, Any]:
        _require_admin(authenticator, authorization)
        return {"items": [_user_dto(u) for u in await master_data_repo.list_users()]}

    @router.post("/users")
    async def upsert_user(
        body: UserUpsertRequest,
        authorization: Annotated[str | None, Header()] = None,
    ) -> dict[str, Any]:
        _require_admin(authenticator, authorization)
        saved = await master_data_repo.upsert_user(
            AppUserRecord(
                user_id=str(uuid.uuid4()),
                email=body.email.strip().lower(),
                full_name=body.full_name.strip(),
                role=body.role,
                approval_limit_vnd=body.approval_limit_vnd,
                department_id=body.department_id,
                manager_user_id=body.manager_user_id,
                is_active=body.is_active,
            )
        )
        return _user_dto(saved)

    @router.get("/policies")
    async def list_policies(
        authorization: Annotated[str | None, Header()] = None,
    ) -> dict[str, Any]:
        _require_admin(authenticator, authorization)
        return {"items": [_policy_dto(p) for p in await master_data_repo.list_approval_policies()]}

    @router.post("/policies")
    async def upsert_policy(
        body: ApprovalPolicyUpsertRequest,
        authorization: Annotated[str | None, Header()] = None,
    ) -> dict[str, Any]:
        _require_admin(authenticator, authorization)
        saved = await master_data_repo.upsert_approval_policy(
            ApprovalPolicyRecord(
                policy_id=body.policy_id or str(uuid.uuid4()),
                department_id=body.department_id,
                category_code=body.category_code.strip().upper(),
                min_amount_vnd=body.min_amount_vnd,
                max_amount_vnd=body.max_amount_vnd,
                required_tier=body.required_tier,
                auto_approve_allowed=body.auto_approve_allowed,
                sla_hours=body.sla_hours,
                is_active=body.is_active,
            )
        )
        return _policy_dto(saved)

    @router.post("/outbox/{outbox_event_id}/retry")
    async def retry_outbox_event(
        outbox_event_id: str,
        authorization: Annotated[str | None, Header()] = None,
    ) -> dict[str, Any]:
        _require_admin(authenticator, authorization)
        if outbox_repo is None or not await outbox_repo.requeue_outbox_event(outbox_event_id):
            raise ResourceNotFoundError(f"OutboxEvent '{outbox_event_id}' not found")
        return {"outbox_event_id": outbox_event_id, "event_status": "PENDING"}

    return router
