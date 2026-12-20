"""PostgreSQL 16 adapter for Enterprise Master Data CRUD tables."""

from decimal import Decimal
from typing import Any

from receiptflow.domain.enums import UserRole
from receiptflow.domain.master_data import (
    ApprovalPolicyRecord,
    AppUserRecord,
    Department,
)


def _row_to_department(r: dict[str, Any]) -> Department:
    return Department(
        department_id=r["department_id"],
        department_code=r["department_code"],
        department_name=r["department_name"],
        monthly_budget_vnd=Decimal(str(r["monthly_budget_vnd"])),
        is_active=bool(r["is_active"]),
        created_at=r["created_at"],
        updated_at=r["updated_at"],
    )


def _row_to_user(r: dict[str, Any]) -> AppUserRecord:
    return AppUserRecord(
        user_id=r["user_id"],
        email=r["email"],
        full_name=r["full_name"],
        role=UserRole(r["role"]),
        approval_limit_vnd=Decimal(str(r["approval_limit_vnd"])),
        department_id=r["department_id"],
        manager_user_id=r["manager_user_id"],
        is_active=bool(r["is_active"]),
        created_at=r["created_at"],
        updated_at=r["updated_at"],
    )


def _row_to_policy(r: dict[str, Any]) -> ApprovalPolicyRecord:
    return ApprovalPolicyRecord(
        policy_id=r["policy_id"],
        department_id=r["department_id"],
        category_code=r["category_code"],
        min_amount_vnd=Decimal(str(r["min_amount_vnd"])),
        max_amount_vnd=(
            Decimal(str(r["max_amount_vnd"])) if r["max_amount_vnd"] is not None else None
        ),
        required_tier=int(r["required_tier"]),
        auto_approve_allowed=bool(r["auto_approve_allowed"]),
        sla_hours=int(r["sla_hours"]),
        is_active=bool(r["is_active"]),
        created_at=r["created_at"],
        updated_at=r["updated_at"],
    )


class AsyncPostgresMasterDataAdapter:
    """PostgreSQL 16 adapter backed by migration 0002 master data tables."""

    def __init__(self, persistence: Any) -> None:
        self._persistence = persistence

    def _pool(self) -> Any:
        pool = getattr(self._persistence, "_pool", None)
        if pool is None:
            raise RuntimeError("PostgreSQL pool is not initialized")
        return pool

    async def list_departments(self) -> list[Department]:
        """Query department table ordered by department_code."""
        async with self._pool().connection() as conn, conn.cursor() as cur:
            rows = await (
                await cur.execute(
                    "SELECT department_id::text, department_code, department_name, "
                    "monthly_budget_vnd, is_active, created_at::text, updated_at::text "
                    "FROM department ORDER BY department_code ASC"
                )
            ).fetchall()
        return [_row_to_department(r) for r in rows]

    async def upsert_department(self, department: Department) -> Department:
        """Insert or update department by department_code."""
        sql = (
            "INSERT INTO department "
            "(department_id, department_code, department_name, monthly_budget_vnd, is_active) "
            "VALUES (%s, %s, %s, %s, %s) "
            "ON CONFLICT (department_code) DO UPDATE SET "
            "department_name = EXCLUDED.department_name, "
            "monthly_budget_vnd = EXCLUDED.monthly_budget_vnd, "
            "is_active = EXCLUDED.is_active, updated_at = NOW() "
            "RETURNING department_id::text, department_code, department_name, "
            "monthly_budget_vnd, is_active, created_at::text, updated_at::text"
        )
        async with self._pool().connection() as conn, conn.cursor() as cur:
            row = await (
                await cur.execute(
                    sql,
                    (
                        department.department_id,
                        department.department_code.upper(),
                        department.department_name,
                        department.monthly_budget_vnd,
                        department.is_active,
                    ),
                )
            ).fetchone()
        return _row_to_department(row)

    async def list_users(self) -> list[AppUserRecord]:
        """Query app_user table ordered by email."""
        async with self._pool().connection() as conn, conn.cursor() as cur:
            rows = await (
                await cur.execute(
                    "SELECT user_id::text, email, full_name, department_id::text, role, "
                    "approval_limit_vnd, manager_user_id::text, is_active, "
                    "created_at::text, updated_at::text FROM app_user ORDER BY email ASC"
                )
            ).fetchall()
        return [_row_to_user(r) for r in rows]

    async def upsert_user(self, user: AppUserRecord) -> AppUserRecord:
        """Insert or update app_user by email."""
        sql = (
            "INSERT INTO app_user "
            "(user_id, email, full_name, department_id, role, approval_limit_vnd, "
            "manager_user_id, is_active) VALUES (%s, %s, %s, %s, %s, %s, %s, %s) "
            "ON CONFLICT (email) DO UPDATE SET full_name = EXCLUDED.full_name, "
            "department_id = EXCLUDED.department_id, role = EXCLUDED.role, "
            "approval_limit_vnd = EXCLUDED.approval_limit_vnd, "
            "manager_user_id = EXCLUDED.manager_user_id, "
            "is_active = EXCLUDED.is_active, updated_at = NOW() "
            "RETURNING user_id::text, email, full_name, department_id::text, role, "
            "approval_limit_vnd, manager_user_id::text, is_active, "
            "created_at::text, updated_at::text"
        )
        async with self._pool().connection() as conn, conn.cursor() as cur:
            row = await (
                await cur.execute(
                    sql,
                    (
                        user.user_id,
                        user.email.strip().lower(),
                        user.full_name,
                        user.department_id,
                        user.role.value,
                        user.approval_limit_vnd,
                        user.manager_user_id,
                        user.is_active,
                    ),
                )
            ).fetchone()
        return _row_to_user(row)

    async def list_approval_policies(self) -> list[ApprovalPolicyRecord]:
        """Query approval_policy table ordered by category_code and min_amount_vnd."""
        async with self._pool().connection() as conn, conn.cursor() as cur:
            rows = await (
                await cur.execute(
                    "SELECT policy_id::text, department_id::text, category_code, "
                    "min_amount_vnd, max_amount_vnd, required_tier, auto_approve_allowed, "
                    "sla_hours, is_active, created_at::text, updated_at::text "
                    "FROM approval_policy ORDER BY category_code ASC, min_amount_vnd ASC"
                )
            ).fetchall()
        return [_row_to_policy(r) for r in rows]

    async def upsert_approval_policy(self, policy: ApprovalPolicyRecord) -> ApprovalPolicyRecord:
        """Insert or update approval_policy by policy_id."""
        sql = (
            "INSERT INTO approval_policy "
            "(policy_id, department_id, category_code, min_amount_vnd, max_amount_vnd, "
            "required_tier, auto_approve_allowed, sla_hours, is_active) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) "
            "ON CONFLICT (policy_id) DO UPDATE SET department_id = EXCLUDED.department_id, "
            "category_code = EXCLUDED.category_code, min_amount_vnd = EXCLUDED.min_amount_vnd, "
            "max_amount_vnd = EXCLUDED.max_amount_vnd, required_tier = EXCLUDED.required_tier, "
            "auto_approve_allowed = EXCLUDED.auto_approve_allowed, "
            "sla_hours = EXCLUDED.sla_hours, is_active = EXCLUDED.is_active, updated_at = NOW() "
            "RETURNING policy_id::text, department_id::text, category_code, "
            "min_amount_vnd, max_amount_vnd, required_tier, auto_approve_allowed, "
            "sla_hours, is_active, created_at::text, updated_at::text"
        )
        async with self._pool().connection() as conn, conn.cursor() as cur:
            row = await (
                await cur.execute(
                    sql,
                    (
                        policy.policy_id,
                        policy.department_id,
                        policy.category_code.upper(),
                        policy.min_amount_vnd,
                        policy.max_amount_vnd,
                        policy.required_tier,
                        policy.auto_approve_allowed,
                        policy.sla_hours,
                        policy.is_active,
                    ),
                )
            ).fetchone()
        return _row_to_policy(row)
