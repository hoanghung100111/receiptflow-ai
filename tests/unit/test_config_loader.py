"""Unit tests verifying multi-environment configuration loading with fail-fast validation."""

from pathlib import Path

import pytest
from pydantic import ValidationError

from receiptflow.config.loader import SettingsLoader


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def test_loads_dev_environment_by_default_with_digests() -> None:
    loader = SettingsLoader(root_dir=_repo_root(), env={"APP_ENV": "dev"})
    settings = loader.load()

    assert settings.app.environment == "dev"
    assert settings.database.backend == "sqlite"
    assert settings.security.require_n8n_hmac is False
    assert settings.pipelines.active_pipeline == "A_paddle_vl_llm"
    assert settings.pipelines.paddle_ocr_vl.use_chart_recognition is False
    assert settings.pipelines.paddle_ocr_vl.use_formula_recognition is False
    assert "{{SPATIAL_OCR_TEXT}}" in settings.prompts["extract_spatial_ocr"]
    assert len(settings.config_sha256) == 64
    assert len(settings.prompts_sha256) == 64


def test_staging_and_production_require_postgres_dsn_and_hmac_secret() -> None:
    with pytest.raises(ValidationError):
        SettingsLoader(root_dir=_repo_root(), env={"APP_ENV": "production"}).load()

    prod_env = {
        "APP_ENV": "production",
        "SERVICE_ROLE": "worker",
        "DATABASE_URL": "postgresql://rf:secret@postgres.internal:5432/receiptflow",
        "N8N_WEBHOOK_SECRET": "super-secret-production-hmac-key-32b",
        "LLM_API_KEY": "sk-prod-llm",
    }
    prod_settings = SettingsLoader(root_dir=_repo_root(), env=prod_env).load()
    assert prod_settings.app.environment == "production"
    assert prod_settings.app.service_role == "worker"
    assert prod_settings.database.backend == "postgres"
    assert prod_settings.database.pool_max_size == 20
    assert prod_settings.security.submit_rate_limit_per_minute == 20
    assert prod_settings.pipelines.llm_extractor.api_key == "sk-prod-llm"


def test_staging_overlay_applies_distinct_pool_limits() -> None:
    staging_env = {
        "APP_ENV": "staging",
        "DATABASE_URL": "postgresql://rf:secret@staging-db:5432/receiptflow",
        "N8N_WEBHOOK_SECRET": "staging-hmac-secret-key",
    }
    staging = SettingsLoader(root_dir=_repo_root(), env=staging_env).load()
    assert staging.app.environment == "staging"
    assert staging.database.backend == "postgres"
    assert staging.database.pool_max_size == 10


def test_rejects_unknown_environment_name() -> None:
    with pytest.raises(ValueError, match="Unsupported APP_ENV"):
        SettingsLoader(root_dir=_repo_root(), env={"APP_ENV": "qa_unknown"}).load()
