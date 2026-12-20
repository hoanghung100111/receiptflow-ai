"""Airflow DAG running weekly DataOps audit plus MLOps drift gate on human corrections."""

from __future__ import annotations

from datetime import datetime, timedelta

from airflow import DAG
from airflow.operators.bash import BashOperator

DEFAULT_ARGS = {
    "owner": "receiptflow-mlops",
    "depends_on_past": False,
    "retries": 1,
    "retry_delay": timedelta(minutes=10),
}

with DAG(
    dag_id="receiptflow_mlops_feedback_loop",
    default_args=DEFAULT_ARGS,
    description="Ramp pattern: weekly human-correction drift audit plus MLOps promotion gate",
    schedule="0 2 * * 1",
    start_date=datetime(2026, 1, 1),
    catchup=False,
    tags=["receiptflow", "mlops", "dataops"],
) as dag:
    dataops_audit = BashOperator(
        task_id="enforce_dataops_manifest_audit",
        bash_command="cd /opt/receiptflow && uv run receiptflow dataops-audit",
    )

    mlops_promotion_gate = BashOperator(
        task_id="enforce_mlops_golden_gate",
        bash_command="cd /opt/receiptflow && uv run receiptflow mlops-gate",
    )

    dataops_audit >> mlops_promotion_gate
