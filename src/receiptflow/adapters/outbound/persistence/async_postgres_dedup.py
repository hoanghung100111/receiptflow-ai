"""Three-layer duplicate receipt queries on PostgreSQL 16 (SHA-256, MIH BIT(64), Semantic)."""

from datetime import date
from decimal import Decimal
from typing import Any

from psycopg_pool import AsyncConnectionPool

from receiptflow.adapters.outbound.persistence.postgres_v2_mappers import map_pg_version
from receiptflow.domain.entities import SubmissionVersion
from receiptflow.domain.identifiers import format_dhash_bitstring, split_dhash_16bit_chunks


class AsyncPostgresDedupMixin:
    """Executes cryptographic, 4-bucket Multi-Index Hashing, plus semantic duplicate queries."""

    _pool: AsyncConnectionPool[Any]

    async def find_version_by_sha256(self, image_sha256: str) -> SubmissionVersion | None:
        """Lookup SubmissionVersion matching exact SHA-256 digest."""
        async with self._pool.connection() as conn, conn.cursor() as cur:
            row = await (
                await cur.execute(
                    "SELECT * FROM submission_version WHERE image_sha256 = %s LIMIT 1",
                    (image_sha256,),
                )
            ).fetchone()
            return map_pg_version(row) if row is not None else None

    async def find_visual_duplicate_dhash(
        self,
        dhash_hex: str,
        *,
        max_hamming: int = 5,
        exclude_case_id: str | None = None,
    ) -> SubmissionVersion | None:
        """Find visually similar receipt via 4-bucket Multi-Index Hashing plus bit_count."""
        if not dhash_hex.strip():
            return None
        b0, b1, b2, b3 = split_dhash_16bit_chunks(dhash_hex)
        bit_str = format_dhash_bitstring(dhash_hex)
        excl_clause = "AND expense_case_id <> %s" if exclude_case_id else ""
        params: list[Any] = [bit_str, b0, b1, b2, b3]
        if exclude_case_id:
            params.append(exclude_case_id)
        params.extend((bit_str, max_hamming))

        sql = f"""
            SELECT *, bit_count(image_dhash # %s::bit(64)) AS dist
            FROM submission_version
            WHERE image_dhash IS NOT NULL
              AND (dhash_b0 = %s OR dhash_b1 = %s OR dhash_b2 = %s OR dhash_b3 = %s)
              {excl_clause}
              AND bit_count(image_dhash # %s::bit(64)) <= %s
            ORDER BY dist ASC
            LIMIT 1
        """
        async with self._pool.connection() as conn, conn.cursor() as cur:
            row = await (await cur.execute(sql, params)).fetchone()
            return map_pg_version(row) if row is not None else None

    async def has_semantic_duplicate(
        self,
        *,
        expense_case_id: str,
        seller_normalized: str | None,
        receipt_date_iso: str | None,
        total_cost: Decimal | None,
        seller_tax_id: str | None = None,
        invoice_number: str | None = None,
    ) -> bool:
        """Check whether another ExpenseCase shares identical tax-invoice or receipt tuple."""
        async with self._pool.connection() as conn, conn.cursor() as cur:
            if seller_tax_id and invoice_number:
                tax_hit = await (
                    await cur.execute(
                        """
                        SELECT 1
                        FROM extraction_run er
                        JOIN submission_version sv
                          ON sv.submission_version_id = er.submission_version_id
                        WHERE sv.expense_case_id <> %s
                          AND er.seller_tax_id = %s
                          AND er.invoice_number = %s
                        LIMIT 1
                        """,
                        (expense_case_id, seller_tax_id, invoice_number),
                    )
                ).fetchone()
                if tax_hit is not None:
                    return True

            if (
                seller_normalized
                and receipt_date_iso
                and len(receipt_date_iso) >= 10
                and total_cost is not None
            ):
                try:
                    dt_val = date.fromisoformat(receipt_date_iso[:10])
                except ValueError:
                    return False
                sem_hit = await (
                    await cur.execute(
                        """
                        SELECT 1
                        FROM extraction_run er
                        JOIN submission_version sv
                          ON sv.submission_version_id = er.submission_version_id
                        WHERE sv.expense_case_id <> %s
                          AND lower(er.seller_normalized) = lower(%s)
                          AND er.receipt_date = %s
                          AND er.total_cost_normalized = %s
                        LIMIT 1
                        """,
                        (expense_case_id, seller_normalized, dt_val, total_cost),
                    )
                ).fetchone()
                return sem_hit is not None
        return False
