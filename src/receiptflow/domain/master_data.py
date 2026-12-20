"""Pure Python domain entities for Enterprise Master Data (Departments, Users, Policies)."""

from dataclasses import dataclass
from decimal import Decimal

from receiptflow.domain.enums import UserRole


@dataclass(frozen=True)
class Department:
    """Enterprise organizational unit owning a monthly expense budget."""

    department_id: str
    department_code: str
    department_name: str
    monthly_budget_vnd: Decimal
    is_active: bool = True
    created_at: str = ""
    updated_at: str = ""


@dataclass(frozen=True)
class AppUserRecord:
    """Enterprise directory user mapped to RBAC role and approval authority limit."""

    user_id: str
    email: str
    full_name: str
    role: UserRole
    approval_limit_vnd: Decimal = Decimal("0")
    department_id: str | None = None
    manager_user_id: str | None = None
    is_active: bool = True
    created_at: str = ""
    updated_at: str = ""


@dataclass(frozen=True)
class ApprovalPolicyRecord:
    """Configurable expense approval rule scoped by department and category."""

    policy_id: str
    category_code: str
    min_amount_vnd: Decimal
    max_amount_vnd: Decimal | None
    required_tier: int = 1
    auto_approve_allowed: bool = False
    sla_hours: int = 24
    department_id: str | None = None
    is_active: bool = True
    created_at: str = ""
    updated_at: str = ""
