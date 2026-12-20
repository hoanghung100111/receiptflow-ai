"""Pydantic schemas validating AI pipelines, normalization lexicon, Ops, response templates."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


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
    spatial_max_lines_before_elision: int = Field(default=65, ge=10, le=500)
    spatial_elision_head_lines: int = Field(default=25, ge=5, le=200)
    spatial_elision_tail_lines: int = Field(default=30, ge=5, le=200)
    circuit_breaker_failure_threshold: int = Field(default=5, ge=1, le=50)
    circuit_breaker_recovery_seconds: float = Field(default=30.0, ge=1.0, le=600.0)
    default_currency: str = Field(default="VND", min_length=3, max_length=8)
    paddle_ocr_vl: PaddleOcrVlSettings
    unlimited_ocr: UnlimitedOcrSettings
    llm_extractor: CloudModelEndpointSettings
    direct_vlm: CloudModelEndpointSettings


class NormalizationLexiconSettings(BaseModel):
    """Externalized Vietnamese receipt normalization keywords, FX table, tolerances."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    currency_aliases: dict[str, str]
    shorthand_thousand_suffixes: tuple[str, ...]
    shorthand_million_suffixes: tuple[str, ...] = ("tr", "triệu", "trieu", "m")
    fx_rates_to_vnd: dict[str, str] = Field(
        default_factory=lambda: {"VND": "1", "MYR": "5700", "USD": "25400"}
    )
    arithmetic_tolerance_vnd: str = "1"
    arithmetic_tolerance_decimal: str = "0.05"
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
    default_simulated_latency_ms: float = Field(default=2000.0, gt=0.0)
    default_simulated_cost_usd: float = Field(default=0.0003, ge=0.0)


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
