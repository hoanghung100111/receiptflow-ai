"""Airflow DAG running daily DBA health checks (XID age, bloat, zero-sum ledger) plus archival."""

from __future__ import annotations

from datetime import datetime, timedelta

from airflow import DAG
from airflow.operators.bash import BashOperator

DEFAULT_ARGS = {
    "owner": "receiptflow-dba",
    "depends_on_past": False,
    "retries": 1,
    "retry_delay": timedelta(minutes=5),
}

with DAG(
    dag_id="receiptflow_dba_maintenance_and_audit",
    default_args=DEFAULT_ARGS,
    description="Daily PostgreSQL 16 XID wraparound guard, bloat audit, and zero-sum ledger check",
    schedule="30 2 * * *",
    start_date=datetime(2026, 1, 1),
    catchup=False,
    tags=["receiptflow", "dba", "postgres", "governance"],
) as dag:
    check_xid_wraparound = BashOperator(
        task_id="check_postgres_xid_wraparound_risk",
        bash_command=(
            'psql "$DATABASE_DIRECT_URL" -v ON_ERROR_STOP=1 -c '
            '"SELECT database_name, xid_age, wraparound_pct FROM v_dba_xid_wraparound_risk;"'
        ),
    )

    check_table_bloat = BashOperator(
        task_id="check_postgres_table_bloat_and_hot_updates",
        bash_command=(
            'psql "$DATABASE_DIRECT_URL" -v ON_ERROR_STOP=1 -c '
            '"SELECT table_name, n_live_tup, n_dead_tup, dead_tuple_pct, n_tup_hot_upd '
            'FROM v_dba_table_bloat_and_vacuum LIMIT 15;"'
        ),
    )

    verify_ledger_zero_sum = BashOperator(
        task_id="verify_double_entry_ledger_zero_sum",
        bash_command=(
            'psql "$DATABASE_DIRECT_URL" -v ON_ERROR_STOP=1 -c '
            '"SELECT COALESCE(SUM(debit_vnd) - SUM(credit_vnd), 0) AS net_imbalance '
            'FROM ledger_entry;"'
        ),
    )

    prune_expired_rate_limit_buckets = BashOperator(
        task_id="prune_expired_rate_limit_windows",
        bash_command=(
            'psql "$DATABASE_DIRECT_URL" -v ON_ERROR_STOP=1 -c '
            '"DELETE FROM rate_limit_window WHERE window_start_epoch < '
            "EXTRACT(EPOCH FROM NOW() - INTERVAL '1 hour')::bigint;\""
        ),
    )

    (
        check_xid_wraparound
        >> check_table_bloat
        >> verify_ledger_zero_sum
        >> prune_expired_rate_limit_buckets
    )
