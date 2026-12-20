"""Async outbound port for Double-Entry Zero-Sum Ledger bookkeeping."""

from decimal import Decimal
from typing import Protocol


class AsyncLedgerPosterPort(Protocol):
    """Posts balanced debit/credit journal entries when an ExpenseCase is approved."""

    async def post_approved_expense(
        self,
        *,
        expense_case_id: str,
        amount_vnd: Decimal,
        category_code: str,
        posted_by_user_id: str,
        idempotency_key: str,
        description: str = "",
    ) -> str:
        """Persist balanced zero-sum journal returning journal_id."""
        ...
