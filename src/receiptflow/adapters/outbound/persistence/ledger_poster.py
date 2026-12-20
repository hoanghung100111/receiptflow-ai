"""Memory plus PostgreSQL 16 adapters for Double-Entry Zero-Sum Ledger posting."""

import uuid
from dataclasses import dataclass
from decimal import Decimal
from typing import Any


@dataclass(frozen=True)
class LedgerLine:
    """Single debit or credit leg belonging to a zero-sum journal."""

    account_code: str
    debit_vnd: Decimal
    credit_vnd: Decimal


@dataclass(frozen=True)
class LedgerJournalRecord:
    """Immutable balanced journal posted for an approved ExpenseCase."""

    journal_id: str
    expense_case_id: str
    idempotency_key: str
    lines: tuple[LedgerLine, ...]


class AsyncInMemoryLedgerPosterAdapter:
    """Zero-Docker in-memory Double-Entry Ledger enforcing SUM(debit) == SUM(credit)."""

    def __init__(self) -> None:
        self._by_key: dict[str, LedgerJournalRecord] = {}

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
        """Record balanced EXPENSE debit and BUDGET credit idempotently."""
        _ = (posted_by_user_id, description)
        if idempotency_key in self._by_key:
            return self._by_key[idempotency_key].journal_id
        if amount_vnd <= Decimal("0"):
            return ""
        lines = (
            LedgerLine(f"EXPENSE:{category_code.upper()}", amount_vnd, Decimal("0")),
            LedgerLine("BUDGET:OPERATING", Decimal("0"), amount_vnd),
        )
        if sum(x.debit_vnd for x in lines) != sum(x.credit_vnd for x in lines):
            raise ValueError("Zero-sum ledger invariant violated")
        rec = LedgerJournalRecord(
            journal_id=str(uuid.uuid4()),
            expense_case_id=expense_case_id,
            idempotency_key=idempotency_key,
            lines=lines,
        )
        self._by_key[idempotency_key] = rec
        return rec.journal_id

    def list_journals(self) -> list[LedgerJournalRecord]:
        """Return all posted journals for verification and reporting."""
        return list(self._by_key.values())


class AsyncPostgresLedgerPosterAdapter:
    """PostgreSQL 16 adapter posting balanced entries to ledger_journal and ledger_entry."""

    def __init__(self, persistence: Any) -> None:
        self._persistence = persistence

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
        """Atomically insert balanced journal + 2 legs validated by zero-sum trigger."""
        if amount_vnd <= Decimal("0"):
            return ""
        pool = getattr(self._persistence, "_pool", None)
        if pool is None:
            raise RuntimeError("PostgreSQL pool is not initialized")

        exp_code = f"EXPENSE:{category_code.upper()}"
        bud_code = "BUDGET:OPERATING"
        journal_id = str(uuid.uuid4())

        async with pool.connection() as conn, conn.transaction(), conn.cursor() as cur:
            existing = await (
                await cur.execute(
                    "SELECT journal_id::text FROM ledger_journal WHERE idempotency_key = %s",
                    (idempotency_key,),
                )
            ).fetchone()
            if existing is not None:
                return str(existing["journal_id"])

            exp_acc = await self._ensure_account(
                cur, exp_code, f"Expense {category_code}", "EXPENSE"
            )
            bud_acc = await self._ensure_account(cur, bud_code, "Operating Budget", "BUDGET")
            posted_by = _safe_uuid(posted_by_user_id)
            await cur.execute(
                "INSERT INTO ledger_journal "
                "(journal_id, expense_case_id, idempotency_key, description, posted_by_user_id) "
                "VALUES (%s, %s, %s, %s, %s)",
                (journal_id, expense_case_id, idempotency_key, description, posted_by),
            )
            await cur.execute(
                "INSERT INTO ledger_entry "
                "(entry_id, journal_id, account_id, debit_vnd, credit_vnd) "
                "VALUES (%s, %s, %s, %s, 0), (%s, %s, %s, 0, %s)",
                (
                    str(uuid.uuid4()),
                    journal_id,
                    exp_acc,
                    amount_vnd,
                    str(uuid.uuid4()),
                    journal_id,
                    bud_acc,
                    amount_vnd,
                ),
            )
        return journal_id

    async def _ensure_account(self, cur: Any, code: str, name: str, account_type: str) -> str:
        row = await (
            await cur.execute(
                "INSERT INTO ledger_account (account_id, account_code, account_name, account_type) "
                "VALUES (%s, %s, %s, %s) "
                "ON CONFLICT (account_code) DO UPDATE SET account_name = EXCLUDED.account_name "
                "RETURNING account_id::text",
                (str(uuid.uuid4()), code, name, account_type),
            )
        ).fetchone()
        return str(row["account_id"])


def _safe_uuid(raw: str) -> str | None:
    try:
        return str(uuid.UUID(raw))
    except ValueError:
        return None
