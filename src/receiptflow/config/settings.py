"""Pydantic schemas validating externalized application settings at startup."""

from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

EnvironmentName = Literal["dev", "staging", "production"]
ServiceRole = Literal["unified", "api", "worker"]


class RuntimeMetaSettings(BaseModel):
    """Application environment metadata."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    name: str = Field(min_length=1)
    environment: EnvironmentName = "dev"
    service_role: ServiceRole = "unified"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"


class ServerSettings(BaseModel):
    """HTTP server binding parameters."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    host: str = Field(min_length=1)
    port: int = Field(ge=1, le=65535)
    cors_origins: tuple[str, ...] = ()
    max_upload_bytes: int = Field(default=10485760, ge=1024, le=52428800)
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

    @model_validator(mode="after")
    def validate_hmac_secret(self) -> "SecuritySettings":
        """Require non-empty webhook secret whenever HMAC verification is enabled."""
        if self.require_n8n_hmac and (
            not self.n8n_webhook_secret or not self.n8n_webhook_secret.strip()
        ):
            raise ValueError("N8N_WEBHOOK_SECRET is required when require_n8n_hmac is true")
        return self


class DatabaseSettings(BaseModel):
    """Relational persistence settings across SQLite dev fallback or PostgreSQL."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    backend: Literal["sqlite", "postgres"] = "sqlite"
    sqlite_path: Path = Path("data/receiptflow_dev.sqlite3")
    database_url: str | None = None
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
    """Receipt image storage plus geometry compression settings."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    backend: Literal["local"] = "local"
    root_dir: Path
    max_image_side_px: int = Field(default=1600, ge=256, le=4096)
    jpeg_quality: int = Field(default=88, ge=50, le=100)
    min_sharpness_score: float = Field(default=45.0, ge=0.0)


class WorkerSettings(BaseModel):
    """Background extraction job queue plus transactional outbox polling bounds."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    poll_interval_seconds: float = Field(default=1.0, gt=0.05, le=60.0)
    job_lease_seconds: int = Field(default=60, ge=10, le=600)
    max_job_attempts: int = Field(default=3, ge=1, le=10)
    outbox_batch_size: int = Field(default=20, ge=1, le=200)
    outbox_lease_seconds: int = Field(default=45, ge=10, le=600)
    max_outbox_attempts: int = Field(default=5, ge=1, le=20)


class AutomationSettings(BaseModel):
    """Outbound n8n webhook endpoints plus timeout policy."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    approved_sync_webhook_url: str = Field(min_length=1)
    change_request_webhook_url: str = Field(min_length=1)
    timeout_seconds: float = Field(default=10.0, gt=0.0, le=120.0)
    max_retries: int = Field(default=2, ge=0, le=5)


class ResourcePathsSettings(BaseModel):
    """Externalized filesystem locations outside source code."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    web_dir: Path
    prompts_dir: Path
    sql_dir: Path
    manifest_path: Path
    golden_eval_path: Path


class PaddleOcrVlSettings(BaseModel):
    """Cloud PaddleOCR-VL document layout parsing parameters."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    endpoint_url: str = Field(min_length=1)
    model: str = Field(min_length=1)
    api_key: str | None = None
    timeout_seconds: float = Field(default=20.0, gt=0.0, le=180.0)
    max_retries: int = Field(default=2, ge=0, le=5)
    retry_base_delay_seconds: float = Field(default=0.5, gt=0.0, le=10.0)
    use_doc_orientation_classify: bool = True
    use_doc_unwarping: bool = True
    use_chart_recognition: bool = False
    use_formula_recognition: bool = False


class UnlimitedOcrSettings(BaseModel):
    """Cloud Baidu Unlimited-OCR multimodal transcription parameters."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    endpoint_url: str = Field(min_length=1)
    model: str = Field(min_length=1)
    api_key: str | None = None
    timeout_seconds: float = Field(default=25.0, gt=0.0, le=180.0)
    max_output_tokens: int = Field(default=4096, ge=256, le=32768)
    temperature: float = Field(default=0.0, ge=0.0, le=2.0)
    max_retries: int = Field(default=2, ge=0, le=5)
    retry_base_delay_seconds: float = Field(default=0.5, gt=0.0, le=10.0)


class CloudModelEndpointSettings(BaseModel):
    """Cloud LLM or VLM structured extraction endpoint parameters."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    endpoint_url: str = Field(min_length=1)
    model: str = Field(min_length=1)
    api_key: str | None = None
    timeout_seconds: float = Field(default=15.0, gt=0.0, le=180.0)
    max_output_tokens: int = Field(default=512, ge=64, le=8192)
    temperature: float = Field(default=0.0, ge=0.0, le=2.0)
    max_pixels: int = Field(default=1290240, ge=65536, le=16777216)
    max_retries: int = Field(default=2, ge=0, le=5)
    retry_base_delay_seconds: float = Field(default=0.5, gt=0.0, le=10.0)
    seed: int = 42
    cost_per_1k_input_tokens_usd: float = Field(default=0.00015, ge=0.0)
    cost_per_1k_output_tokens_usd: float = Field(default=0.00060, ge=0.0)


class PipelinesSettings(BaseModel):
    """Combined settings for comparative AI Pipelines A, B, C."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    active_pipeline: Literal["A_paddle_vl_llm", "B_direct_vlm", "C_unlimited_ocr_llm"] = (
        "A_paddle_vl_llm"
    )
    spatial_y_tolerance_ratio: float = Field(default=0.55, gt=0.05, le=2.0)
    default_currency: str = Field(default="VND", min_length=3, max_length=8)
    paddle_ocr_vl: PaddleOcrVlSettings
    unlimited_ocr: UnlimitedOcrSettings
    llm_extractor: CloudModelEndpointSettings
    direct_vlm: CloudModelEndpointSettings


class NormalizationLexiconSettings(BaseModel):
    """Externalized Vietnamese receipt normalization keywords."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    currency_aliases: dict[str, str]
    shorthand_thousand_suffixes: tuple[str, ...]
    total_line_keywords: tuple[str, ...]
    subtotal_keywords: tuple[str, ...]
    discount_keywords: tuple[str, ...]
    tax_keywords: tuple[str, ...]
    non_total_cash_keywords: tuple[str, ...]
    seller_prefix_stopwords: tuple[str, ...]


class DataOpsSettings(BaseModel):
    """Dataset manifest governance thresholds."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    min_manifest_records: int = Field(default=1, ge=1)
    require_unique_ids: bool = True
    require_group_split_disjoint: bool = True
    allowed_splits: tuple[str, ...] = ("dev", "val", "test", "workflow")
    enforce_external_api_gate: bool = True


class MlOpsGateSettings(BaseModel):
    """Multi-metric receipt extraction promotion gate thresholds."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    max_seller_cer: float = Field(default=0.18, ge=0.0, le=1.0)
    min_seller_exact_match: float = Field(default=0.80, ge=0.0, le=1.0)
    min_timestamp_exact_match: float = Field(default=0.85, ge=0.0, le=1.0)
    min_total_cost_exact_match: float = Field(default=0.90, ge=0.0, le=1.0)
    min_document_exact_match: float = Field(default=0.75, ge=0.0, le=1.0)
    max_failure_ratio: float = Field(default=0.05, ge=0.0, le=1.0)
    max_extraction_p95_ms: float = Field(default=15000.0, gt=0.0)
    bootstrap_resamples: int = Field(default=200, ge=10, le=5000)
    random_seed: int = 42


class SloSettings(BaseModel):
    """Multi-window SRE burn-rate plus receipt drift alerting thresholds."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    availability_target: float = Field(default=0.99, gt=0.0, lt=1.0)
    latency_target: float = Field(default=0.95, gt=0.0, lt=1.0)
    latency_threshold_ms: float = Field(default=8000.0, gt=0.0)
    long_window_seconds: int = Field(default=3600, ge=60)
    short_window_seconds: int = Field(default=300, ge=10)
    page_burn_rate: float = Field(default=14.4, gt=0.0)
    ticket_burn_rate: float = Field(default=3.0, gt=0.0)
    max_human_correction_drift_ratio: float = Field(default=0.25, ge=0.0, le=1.0)
    max_ambiguous_amount_ratio: float = Field(default=0.30, ge=0.0, le=1.0)
    max_sync_failure_ratio: float = Field(default=0.10, ge=0.0, le=1.0)
    minimum_events_for_alert: int = Field(default=5, ge=1)


class OpsSettings(BaseModel):
    """Combined DataOps, MLOps gate, SRE/AIOps settings."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    dataops: DataOpsSettings = Field(default_factory=DataOpsSettings)
    mlops_gate: MlOpsGateSettings = Field(default_factory=MlOpsGateSettings)
    slo: SloSettings = Field(default_factory=SloSettings)


class ResponseTemplatesSettings(BaseModel):
    """Externalized Vietnamese workflow message templates."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    default_change_request_template: str = Field(min_length=1)
    manual_fallback_notice: str = Field(min_length=1)
    duplicate_warning_notice: str = Field(min_length=1)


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
