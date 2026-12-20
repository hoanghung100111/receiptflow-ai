"""Zero-Docker in-memory adapter for Enterprise Master Data CRUD."""

from datetime import UTC, datetime
from decimal import Decimal

from receiptflow.domain.enums import UserRole
from receiptflow.domain.master_data import (
    ApprovalPolicyRecord,
    AppUserRecord,
    Department,
)


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


class AsyncInMemoryMasterDataAdapter:
    """In-memory Master Data store seeded with starter enterprise defaults."""

    def __init__(self) -> None:
        now = _now_iso()
        eng = Department(
            department_id="dept-0000-0000-0000-000000000001",
            department_code="ENG",
            department_name="Engineering",
            monthly_budget_vnd=Decimal("150000000"),
            created_at=now,
            updated_at=now,
        )
        sales = Department(
            department_id="dept-0000-0000-0000-000000000002",
            department_code="SALES",
            department_name="Commercial & Sales",
            monthly_budget_vnd=Decimal("200000000"),
            created_at=now,
            updated_at=now,
        )
        self._departments: dict[str, Department] = {
            eng.department_code: eng,
            sales.department_code: sales,
        }
        self._users: dict[str, AppUserRecord] = {
            "submitter@receiptflow.local": AppUserRecord(
                user_id="11111111-1111-1111-1111-111111111111",
                email="submitter@receiptflow.local",
                full_name="Demo Submitter",
                role=UserRole.SUBMITTER,
                department_id=eng.department_id,
                created_at=now,
                updated_at=now,
            ),
            "finance@receiptflow.local": AppUserRecord(
                user_id="22222222-2222-2222-2222-222222222222",
                email="finance@receiptflow.local",
                full_name="Demo Finance Reviewer",
                role=UserRole.REVIEWER,
                approval_limit_vnd=Decimal("500000000"),
                department_id=sales.department_id,
                created_at=now,
                updated_at=now,
            ),
        }
        default_policy = ApprovalPolicyRecord(
            policy_id="pol-0000-0000-0000-000000000001",
            category_code="GENERAL",
            min_amount_vnd=Decimal("0"),
            max_amount_vnd=Decimal("5000000"),
            required_tier=1,
            auto_approve_allowed=True,
            sla_hours=24,
            department_id=eng.department_id,
            created_at=now,
            updated_at=now,
        )
        self._policies: dict[str, ApprovalPolicyRecord] = {default_policy.policy_id: default_policy}

    async def list_departments(self) -> list[Department]:
        """Return departments sorted by code."""
        return sorted(self._departments.values(), key=lambda d: d.department_code)

    async def upsert_department(self, department: Department) -> Department:
        """Insert or update department keyed by department_code."""
        now = _now_iso()
        code = department.department_code.upper()
        existing = self._departments.get(code)
        saved = Department(
            department_id=existing.department_id if existing else department.department_id,
            department_code=code,
            department_name=department.department_name,
            monthly_budget_vnd=department.monthly_budget_vnd,
            is_active=department.is_active,
            created_at=existing.created_at if existing else now,
            updated_at=now,
        )
        self._departments[code] = saved
        return saved

    async def list_users(self) -> list[AppUserRecord]:
        """Return users sorted by email."""
        return sorted(self._users.values(), key=lambda u: u.email)

    async def upsert_user(self, user: AppUserRecord) -> AppUserRecord:
        """Insert or update directory user keyed by normalized email."""
        now = _now_iso()
        email = user.email.strip().lower()
        existing = self._users.get(email)
        saved = AppUserRecord(
            user_id=existing.user_id if existing else user.user_id,
            email=email,
            full_name=user.full_name,
            role=user.role,
            approval_limit_vnd=user.approval_limit_vnd,
            department_id=user.department_id,
            manager_user_id=user.manager_user_id,
            is_active=user.is_active,
            created_at=existing.created_at if existing else now,
            updated_at=now,
        )
        self._users[email] = saved
        return saved

    async def list_approval_policies(self) -> list[ApprovalPolicyRecord]:
        """Return policies sorted by category and min_amount_vnd."""
        return sorted(
            self._policies.values(),
            key=lambda p: (p.category_code, p.min_amount_vnd),
        )

    async def upsert_approval_policy(self, policy: ApprovalPolicyRecord) -> ApprovalPolicyRecord:
        """Insert or update approval policy keyed by policy_id."""
        now = _now_iso()
        existing = self._policies.get(policy.policy_id)
        saved = ApprovalPolicyRecord(
            policy_id=policy.policy_id,
            category_code=policy.category_code.upper(),
            min_amount_vnd=policy.min_amount_vnd,
            max_amount_vnd=policy.max_amount_vnd,
            required_tier=policy.required_tier,
            auto_approve_allowed=policy.auto_approve_allowed,
            sla_hours=policy.sla_hours,
            department_id=policy.department_id,
            is_active=policy.is_active,
            created_at=existing.created_at if existing else now,
            updated_at=now,
        )
        self._policies[saved.policy_id] = saved
        return saved
