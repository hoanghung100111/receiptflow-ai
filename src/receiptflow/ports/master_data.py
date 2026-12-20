"""Async outbound repository port for Enterprise Master Data CRUD."""

from typing import Protocol

from receiptflow.domain.master_data import (
    ApprovalPolicyRecord,
    AppUserRecord,
    Department,
)


class AsyncMasterDataRepositoryPort(Protocol):
    """Persistence contract for departments, directory users, and approval policies."""

    async def list_departments(self) -> list[Department]:
        """Return all departments ordered by department_code."""
        ...

    async def upsert_department(self, department: Department) -> Department:
        """Create or update a department record by department_code."""
        ...

    async def list_users(self) -> list[AppUserRecord]:
        """Return all enterprise directory users ordered by email."""
        ...

    async def upsert_user(self, user: AppUserRecord) -> AppUserRecord:
        """Create or update an enterprise directory user by email."""
        ...

    async def list_approval_policies(self) -> list[ApprovalPolicyRecord]:
        """Return all approval policies ordered by category and min_amount_vnd."""
        ...

    async def upsert_approval_policy(self, policy: ApprovalPolicyRecord) -> ApprovalPolicyRecord:
        """Create or update an approval policy by policy_id."""
        ...
