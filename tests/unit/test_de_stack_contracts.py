"""Contract tests validating Debezium CDC, Airflow DAGs, Spark job, dbt models, DE Compose."""

import ast
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_debezium_postgres_cdc_connector_enforces_zero_overlap_with_operational_outbox() -> None:
    connector_path = ROOT / "de" / "debezium" / "receiptflow-postgres-connector.json"
    data = json.loads(connector_path.read_text(encoding="utf-8"))
    cfg = data["config"]

    assert cfg["plugin.name"] == "pgoutput"
    assert "public.outbox_event" not in cfg["table.include.list"]
    for table in (
        "expense_case",
        "review_decision",
        "extraction_run",
        "sync_record",
        "ledger_journal",
        "ledger_entry",
    ):
        assert f"public.{table}" in cfg["table.include.list"]


def test_airflow_dags_and_spark_job_parse_as_valid_python_ast() -> None:
    py_files = [
        ROOT / "de" / "spark" / "reconcile_expenses_job.py",
        ROOT / "de" / "airflow" / "dags" / "receiptflow_eod_reconciliation_dag.py",
        ROOT / "de" / "airflow" / "dags" / "receiptflow_mlops_feedback_dag.py",
        ROOT / "de" / "airflow" / "dags" / "receiptflow_dba_maintenance_dag.py",
    ]
    for path in py_files:
        assert path.is_file(), f"Missing DE artifact: {path}"
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        assert tree.body


def test_dbt_models_and_de_compose_overlay_exist_with_required_services() -> None:
    dbt_files = [
        ROOT / "de" / "dbt" / "dbt_project.yml",
        ROOT / "de" / "dbt" / "models" / "staging" / "stg_expense_cases.sql",
        ROOT / "de" / "dbt" / "models" / "marts" / "mart_department_spend.sql",
        ROOT / "de" / "dbt" / "models" / "marts" / "mart_ai_correction_drift.sql",
    ]
    for path in dbt_files:
        assert path.is_file()
        assert path.read_text(encoding="utf-8").strip()

    compose_text = (ROOT / "docker" / "docker-compose.de.yml").read_text(encoding="utf-8")
    for service in ("wal_level=logical", "redpanda:", "debezium-connect:", "minio:", "airflow:"):
        assert service in compose_text


def test_dba_production_configs_and_zero_sum_ledger_migration_exist() -> None:
    pg_conf = (ROOT / "configs" / "postgres" / "postgresql.conf").read_text(encoding="utf-8")
    for setting in (
        "wal_level = logical",
        "statement_timeout",
        "lock_timeout",
        "max_slot_wal_keep_size",
        "pg_stat_statements",
    ):
        assert setting in pg_conf

    pgb = (ROOT / "configs" / "postgres" / "pgbouncer.ini").read_text(encoding="utf-8")
    assert "pool_mode = transaction" in pgb

    mig2 = (ROOT / "migrations" / "0002_enterprise_master_ledger_and_dba_tuning.sql").read_text(
        encoding="utf-8"
    )
    for token in (
        "CREATE TABLE IF NOT EXISTS department",
        "CREATE TABLE IF NOT EXISTS app_user",
        "CREATE TABLE IF NOT EXISTS approval_policy",
        "CREATE TABLE IF NOT EXISTS ledger_entry",
        "enforce_ledger_journal_zero_sum",
        "fillfactor = 80",
    ):
        assert token in mig2

    mig3 = (ROOT / "migrations" / "0003_covering_indexes_and_dba_views.sql").read_text(
        encoding="utf-8"
    )
    for token in (
        "INCLUDE (expense_case_id)",
        "CREATE UNLOGGED TABLE IF NOT EXISTS rate_limit_window",
        "v_dba_table_bloat_and_vacuum",
        "v_dba_xid_wraparound_risk",
        "v_dba_index_usage",
    ):
        assert token in mig3

    caddy = (ROOT / "Caddyfile").read_text(encoding="utf-8")
    assert "lb_policy least_conn" in caddy
    assert "health_uri /health/ready" in caddy
