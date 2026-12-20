"""PySpark End-of-Day reconciliation job joining approved ExpenseCases with bank statements."""

from __future__ import annotations

import argparse
from typing import Any


def build_reconciliation_df(
    expenses_df: Any,
    bank_df: Any,
    *,
    tolerance_vnd: float = 1.0,
) -> Any:
    """Join approved expenses against bank settlements classifying match status."""
    from pyspark.sql import functions as F

    joined = expenses_df.alias("e").join(
        bank_df.alias("b"),
        (F.col("e.expense_case_id") == F.col("b.reference_case_id"))
        | (
            (F.col("e.receipt_date") == F.col("b.settlement_date"))
            & (
                F.abs(F.col("e.base_total_cost_vnd") - F.col("b.amount_vnd"))
                <= F.lit(tolerance_vnd)
            )
        ),
        how="full_outer",
    )

    return joined.select(
        F.coalesce(F.col("e.expense_case_id"), F.col("b.reference_case_id")).alias(
            "expense_case_id"
        ),
        F.col("e.case_code"),
        F.col("e.category_code"),
        F.col("e.base_total_cost_vnd").alias("approved_amount_vnd"),
        F.col("b.transaction_id").alias("bank_transaction_id"),
        F.col("b.amount_vnd").alias("bank_settled_vnd"),
        F.when(
            F.col("e.expense_case_id").isNotNull() & F.col("b.transaction_id").isNull(),
            F.lit("UNSETTLED_EXPENSE"),
        )
        .when(
            F.col("e.expense_case_id").isNull() & F.col("b.transaction_id").isNotNull(),
            F.lit("MISSING_RECEIPT"),
        )
        .when(
            F.abs(F.col("e.base_total_cost_vnd") - F.col("b.amount_vnd")) <= F.lit(tolerance_vnd),
            F.lit("MATCHED"),
        )
        .otherwise(F.lit("AMOUNT_MISMATCH"))
        .alias("reconciliation_status"),
        F.current_timestamp().alias("reconciled_at_utc"),
    )


def main() -> None:
    """Execute PySpark reconciliation reading Bronze/Silver Parquet and writing Gold output."""
    parser = argparse.ArgumentParser(description="ReceiptFlow EOD Expense Reconciliation Job")
    parser.add_argument("--expenses-uri", required=True)
    parser.add_argument("--bank-uri", required=True)
    parser.add_argument("--output-uri", required=True)
    parser.add_argument("--tolerance-vnd", type=float, default=1.0)
    args = parser.parse_args()

    from pyspark.sql import SparkSession

    spark = (
        SparkSession.builder.appName("receiptflow-eod-reconciliation")
        .config("spark.sql.session.timeZone", "UTC")
        .getOrCreate()
    )
    try:
        expenses_df = spark.read.parquet(args.expenses_uri)
        bank_df = spark.read.parquet(args.bank_uri)
        result_df = build_reconciliation_df(expenses_df, bank_df, tolerance_vnd=args.tolerance_vnd)
        result_df.write.mode("overwrite").parquet(args.output_uri)
    finally:
        spark.stop()


if __name__ == "__main__":
    main()
