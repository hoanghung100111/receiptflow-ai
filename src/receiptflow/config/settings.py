"""Pydantic schemas validating externalized application settings at startup."""

from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from receiptflow.config.ai_settings import (
    CloudModelEndpointSettings,
    DataOpsSettings,
    MlOpsGateSettings,
    NormalizationLexiconSettings,
    OpsSettings,
    PaddleOcrVlSettings,
    PipelinesSettings,
    ResponseTemplatesSettings,
    SloSettings,
    UnlimitedOcrSettings,
)

__all__ = [
    "AppSettings",
    "AutomationSettings",
    "CloudModelEndpointSettings",
    "DataOpsSettings",
    "DatabaseSettings",
    "EnvironmentName",
    "MlOpsGateSettings",
    "NormalizationLexiconSettings",
    "OpsSettings",
    "PaddleOcrVlSettings",
    "PipelinesSettings",
    "ResourcePathsSettings",
    "ResponseTemplatesSettings",
    "RuntimeMetaSettings",
    "SecuritySettings",
    "ServerSettings",
    "ServiceRole",
    "SloSettings",
    "StorageSettings",
    "UnlimitedOcrSettings",
    "WorkerSettings",
]

EnvironmentName = Literal["dev", "staging", "production"]
ServiceRole = Literal["unified", "api", "worker", "worker-extraction", "worker-outbox"]


class RuntimeMetaSettings(BaseModel):
    """Application environment metadata."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    name: str = Field(min_length=1)
    environment: EnvironmentName = "dev"
    service_role: ServiceRole = "unified"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"


class ServerSettings(BaseModel):
    """HTTP server binding, upload chunking, RFC 9457 error URI parameters."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    host: str = Field(min_length=1)
    port: int = Field(ge=1, le=65535)
    cors_origins: tuple[str, ...] = ()
    max_upload_bytes: int = Field(default=10485760, ge=1024, le=52428800)
    upload_chunk_bytes: int = Field(default=65536, ge=4096, le=1048576)
    media_cache_max_age_seconds: int = Field(default=86400, ge=0, le=31536000)
    presign_ttl_seconds: int = Field(default=300, ge=30, le=3600)
    problem_type_base_uri: str = Field(default="https://receiptflow.internal/errors", min_length=1)
    rate_limit_retry_after_seconds: int = Field(default=60, ge=1, le=3600)
    allowed_mime_types: tuple[str, ...] = ("image/jpeg", "image/png", "image/webp")


class SecuritySettings(BaseModel):
    """Authentication, webhook signature verification, rate-limit parameters."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    auth_enabled: bool = True
    api_auth_tokens_json: str = "{}"
    rate_limit_enabled: bool = True
    submit_rate_limit_per_minute: int = Field(default=30, ge=1, le=10000)
    review_rate_limit_per_minute: int = Field(default=60, ge=1, le=10000)
    rate_limit_window_seconds: int = Field(default=60, ge=1, le=3600)
    require_n8n_hmac: bool = True
    n8n_webhook_secret: str | None = None
    max_webhook_skew_seconds: int = Field(default=300, ge=30, le=3600)
    default_approval_limit_vnd: int = Field(default=500000000, ge=0)
    oidc_enabled: bool = False
    oidc_issuer: str = ""
    oidc_audience: str = ""
    oidc_userinfo_url: str = ""
    oidc_jwt_hs256_secret: str | None = None
    oidc_admin_groups: tuple[str, ...] = ("receiptflow-admins",)
    oidc_reviewer_groups: tuple[str, ...] = ("receiptflow-finance",)
    oidc_default_role: Literal["SUBMITTER", "REVIEWER", "ADMIN"] = "SUBMITTER"

    @model_validator(mode="after")
    def validate_hmac_secret(self) -> "SecuritySettings":
        """Require non-empty webhook secret whenever HMAC verification is enabled."""
        if self.require_n8n_hmac and (
            not self.n8n_webhook_secret or not self.n8n_webhook_secret.strip()
        ):
            raise ValueError("N8N_WEBHOOK_SECRET is required when require_n8n_hmac is true")
        return self


class DatabaseSettings(BaseModel):
    """Relational persistence settings for zero-Docker memory dev or PostgreSQL 16."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    backend: Literal["memory", "postgres"] = "memory"
    database_url: str | None = None
    read_database_url: str | None = None
    direct_database_url: str | None = None
    connect_timeout_seconds: float = Field(default=5.0, gt=0.0, le=60.0)
    pool_min_size: int = Field(default=1, ge=1, le=100)
    pool_max_size: int = Field(default=10, ge=1, le=200)

    @model_validator(mode="after")
    def validate_postgres_url(self) -> "DatabaseSettings":
        """Require PostgreSQL connection URL whenever postgres backend is active."""
        if self.backend == "postgres" and (not self.database_url or not self.database_url.strip()):
            raise ValueError("DATABASE_URL is required when database.backend is 'postgres'")
        return self


class StorageSettings(BaseModel):
    """Receipt media storage plus optional S3/R2 SigV4 presigner settings."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    backend: Literal["local", "s3"] = "local"
    root_dir: Path
    max_image_side_px: int = Field(default=1600, ge=256, le=4096)
    max_image_pixels: int = Field(default=36_000_000, ge=1_000_000, le=200_000_000)
    max_pdf_pages: int = Field(default=3, ge=1, le=20)
    jpeg_quality: int = Field(default=88, ge=50, le=100)
    min_sharpness_score: float = Field(default=45.0, ge=0.0)
    s3_endpoint_url: str | None = None
    s3_bucket: str | None = None
    s3_access_key_id: str | None = None
    s3_secret_access_key: str | None = None
    s3_region: str = "auto"


class WorkerSettings(BaseModel):
    """Concurrent extraction worker, outbox dispatcher, STP policy bounds."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    poll_interval_seconds: float = Field(default=2.0, gt=0.05, le=60.0)
    job_lease_seconds: int = Field(default=90, ge=10, le=600)
    heartbeat_interval_seconds: float = Field(default=25.0, gt=1.0, le=120.0)
    max_job_attempts: int = Field(default=3, ge=1, le=10)
    extraction_concurrency: int = Field(default=20, ge=1, le=100)
    outbox_concurrency: int = Field(default=10, ge=1, le=100)
    outbox_batch_size: int = Field(default=20, ge=1, le=200)
    outbox_lease_seconds: int = Field(default=45, ge=10, le=600)
    max_outbox_attempts: int = Field(default=5, ge=1, le=20)
    auto_approve_enabled: bool = False
    auto_approve_limit_vnd: int = Field(default=200000, ge=0)
    tier1_approval_limit_vnd: int = Field(default=5000000, ge=0)
    prespend_budget_tolerance_ratio: float = Field(default=0.05, ge=0.0, le=1.0)
    extraction_heartbeat_path: Path = Path("/tmp/receiptflow_worker_extraction.json")
    outbox_heartbeat_path: Path = Path("/tmp/receiptflow_worker_outbox.json")
    healthcheck_max_age_seconds: float = Field(default=35.0, gt=1.0, le=600.0)
    shutdown_grace_seconds: float = Field(default=25.0, ge=1.0, le=300.0)


class AutomationSettings(BaseModel):
    """Outbound direct Google Sheets sink plus optional n8n webhook endpoints."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    approved_sync_webhook_url: str = Field(min_length=1)
    change_request_webhook_url: str = Field(min_length=1)
    timeout_seconds: float = Field(default=10.0, gt=0.0, le=120.0)
    max_retries: int = Field(default=2, ge=0, le=5)
    google_sheets_api_base_url: str = Field(
        default="https://sheets.googleapis.com/v4/spreadsheets", min_length=1
    )
    google_sheets_spreadsheet_id: str | None = None
    google_sheets_sheet_name: str = "Expenses"
    google_sheets_access_token: str | None = None
    chat_provider: Literal["none", "slack", "teams", "telegram"] = "none"
    chat_notification_webhook_url: str = ""
    public_portal_url: str = "http://localhost:8000"


class ResourcePathsSettings(BaseModel):
    """Externalized filesystem locations outside source code."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    web_dir: Path
    prompts_dir: Path
    sql_dir: Path
    manifest_path: Path
    golden_eval_path: Path


class AppSettings(BaseModel):
    """Root immutable configuration container validated at process startup."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    root_dir: Path
    app: RuntimeMetaSettings
    server: ServerSettings
    security: SecuritySettings
    database: DatabaseSettings
    storage: StorageSettings
    worker: WorkerSettings
    automation: AutomationSettings
    paths: ResourcePathsSettings
    pipelines: PipelinesSettings
    lexicon: NormalizationLexiconSettings
    ops: OpsSettings
    responses: ResponseTemplatesSettings
    prompts: dict[str, str]
    config_sha256: str = Field(min_length=64, max_length=64)
    prompts_sha256: str = Field(min_length=64, max_length=64)
