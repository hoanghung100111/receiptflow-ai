"""Airflow DAG orchestrating daily End-of-Day Spark reconciliation plus dbt finance marts."""

from __future__ import annotations

from datetime import datetime, timedelta

from airflow import DAG
from airflow.operators.bash import BashOperator

DEFAULT_ARGS = {
    "owner": "receiptflow-data-platform",
    "depends_on_past": False,
    "retries": 2,
    "retry_delay": timedelta(minutes=5),
}

with DAG(
    dag_id="receiptflow_eod_reconciliation",
    default_args=DEFAULT_ARGS,
    description="Brex/Ramp pattern: daily Spark bank reconciliation plus dbt spend marts",
    schedule="0 1 * * *",
    start_date=datetime(2026, 1, 1),
    catchup=False,
    tags=["receiptflow", "finance", "spark", "dbt"],
) as dag:
    verify_cdc_connector = BashOperator(
        task_id="verify_debezium_cdc_health",
        bash_command=(
            "curl -sf http://debezium-connect:8083/connectors/"
            "receiptflow-postgres-cdc-connector/status"
        ),
    )

    run_spark_reconciliation = BashOperator(
        task_id="run_spark_eod_reconciliation",
        bash_command=(
            "spark-submit /opt/receiptflow/de/spark/reconcile_expenses_job.py "
            "--expenses-uri s3a://receiptflow-lakehouse/silver/approved_expenses "
            "--bank-uri s3a://receiptflow-lakehouse/bronze/bank_statements/{{ ds }} "
            "--output-uri s3a://receiptflow-lakehouse/gold/eod_reconciliation/{{ ds }}"
        ),
    )

    run_dbt_finance_marts = BashOperator(
        task_id="run_dbt_finance_marts",
        bash_command="cd /opt/receiptflow/de/dbt && dbt build --profiles-dir .",
    )

    verify_cdc_connector >> run_spark_reconciliation >> run_dbt_finance_marts
