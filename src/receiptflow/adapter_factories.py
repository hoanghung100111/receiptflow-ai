"""Outbound adapter factories assembling AI pipelines, Postgres pools, sinks, S3 presigners."""

import logging
import sys
from decimal import Decimal

from receiptflow.adapters.outbound.ai_cloud.circuit_breaker import ProviderCircuitBreaker
from receiptflow.adapters.outbound.ai_cloud.cloud_llm_vlm_adapters import (
    CloudDirectVlmPipelineAdapter,
    CloudStructuredLlmAdapter,
    TwoStageOcrLlmPipelineAdapter,
)
from receiptflow.adapters.outbound.ai_cloud.cloud_ocr_adapters import (
    CloudPaddleOcrVlAdapter,
    CloudUnlimitedOcrAdapter,
)
from receiptflow.adapters.outbound.ai_cloud.privacy_gate import (
    FallbackExtractionPipelineAdapter,
    PrivacyGatedPipelineAdapter,
)
from receiptflow.adapters.outbound.n8n.http_n8n_dispatcher import HttpN8nWebhookAdapter
from receiptflow.adapters.outbound.persistence.async_memory_repository import (
    AsyncInMemoryPersistenceAdapter,
)
from receiptflow.adapters.outbound.persistence.async_postgres_repository import (
    AsyncPostgresPersistenceAdapter,
)
from receiptflow.adapters.outbound.persistence.ledger_poster import (
    AsyncInMemoryLedgerPosterAdapter,
    AsyncPostgresLedgerPosterAdapter,
)
from receiptflow.adapters.outbound.persistence.memory_master_data_repository import (
    AsyncInMemoryMasterDataAdapter,
)
from receiptflow.adapters.outbound.persistence.postgres_master_data_repository import (
    AsyncPostgresMasterDataAdapter,
)
from receiptflow.adapters.outbound.sinks.chat_notifier import (
    ChatNotificationAdapter,
    CompositeSyncSinkAdapter,
)
from receiptflow.adapters.outbound.sinks.direct_google_sheets import (
    DirectGoogleSheetsSyncAdapter,
)
from receiptflow.adapters.outbound.storage.local_receipt_storage import (
    LocalReceiptStorageAdapter,
)
from receiptflow.adapters.outbound.storage.s3_sigv4_storage import S3SigV4Presigner
from receiptflow.adapters.security.oidc_authenticator import OidcCompositeAuthenticatorAdapter
from receiptflow.adapters.security.postgres_rate_limiter import PostgresUnloggedRateLimiterAdapter
from receiptflow.adapters.security.sliding_window_rate_limiter import (
    SlidingWindowRateLimiterAdapter,
)
from receiptflow.adapters.security.token_authenticator import TokenHmacAuthenticatorAdapter
from receiptflow.config.settings import AppSettings
from receiptflow.domain.policy_engine import ExpensePolicyConfig, ExpensePolicyEngine
from receiptflow.domain.spatial_layout import SpatialLayoutBuilder
from receiptflow.domain.value_objects import NormalizationLexicon
from receiptflow.ports.ai_extraction import ExtractionPipelinePort
from receiptflow.ports.automation import AsyncSyncSinkPort
from receiptflow.ports.ledger import AsyncLedgerPosterPort
from receiptflow.ports.master_data import AsyncMasterDataRepositoryPort
from receiptflow.ports.security import RateLimiterPort


def build_lexicon(settings: AppSettings) -> NormalizationLexicon:
    """Construct immutable domain NormalizationLexicon from external TOML config."""
    return NormalizationLexicon(**settings.lexicon.model_dump())


def build_pipeline_adapter(
    settings: AppSettings, pipeline_code: str | None = None
) -> ExtractionPipelinePort:
    """Instantiate configured Cloud AI pipeline wrapped in PrivacyGatedPipelineAdapter."""
    chosen = pipeline_code or settings.pipelines.active_pipeline
    pipes = settings.pipelines
    layout_builder = SpatialLayoutBuilder(
        y_tolerance_ratio=pipes.spatial_y_tolerance_ratio,
        max_lines_before_elision=pipes.spatial_max_lines_before_elision,
        elision_head_lines=pipes.spatial_elision_head_lines,
        elision_tail_lines=pipes.spatial_elision_tail_lines,
    )
    extractor = CloudStructuredLlmAdapter(**pipes.llm_extractor.model_dump(exclude={"max_pixels"}))
    direct_vlm = CloudDirectVlmPipelineAdapter(
        **pipes.direct_vlm.model_dump(exclude={"seed"}),
        prompt_template=settings.prompts["extract_direct_vlm"],
    )

    if chosen == "B_direct_vlm":
        return PrivacyGatedPipelineAdapter(direct_vlm, is_external_cloud=True)

    if chosen == "C_unlimited_ocr_llm":
        primary: ExtractionPipelinePort = TwoStageOcrLlmPipelineAdapter(
            pipeline_code="C_unlimited_ocr_llm",
            ocr_engine=CloudUnlimitedOcrAdapter(
                **pipes.unlimited_ocr.model_dump(),
                transcription_prompt=settings.prompts["unlimited_ocr"],
            ),
            extractor=extractor,
            layout_builder=layout_builder,
            prompt_template=settings.prompts["extract_spatial_ocr"],
        )
    else:
        primary = TwoStageOcrLlmPipelineAdapter(
            pipeline_code="A_paddle_vl_llm",
            ocr_engine=CloudPaddleOcrVlAdapter(**pipes.paddle_ocr_vl.model_dump()),
            extractor=extractor,
            layout_builder=layout_builder,
            prompt_template=settings.prompts["extract_spatial_ocr"],
        )

    breaker = ProviderCircuitBreaker(
        failure_threshold=pipes.circuit_breaker_failure_threshold,
        recovery_timeout_seconds=pipes.circuit_breaker_recovery_seconds,
    )
    with_fallback = FallbackExtractionPipelineAdapter(
        primary, fallback=direct_vlm, circuit_breaker=breaker
    )
    return PrivacyGatedPipelineAdapter(with_fallback, is_external_cloud=True)


def build_persistence(
    settings: AppSettings,
) -> AsyncInMemoryPersistenceAdapter | AsyncPostgresPersistenceAdapter:
    """Construct PostgreSQL 16 async pool or zero-Docker in-memory persistence adapter."""
    if settings.database.backend == "postgres":
        assert settings.database.database_url is not None
        return AsyncPostgresPersistenceAdapter(
            dsn=settings.database.database_url,
            read_dsn=settings.database.read_database_url,
            direct_dsn=settings.database.direct_database_url,
            migrations_dir=settings.paths.sql_dir,
            min_size=settings.database.pool_min_size,
            max_size=settings.database.pool_max_size,
            timeout_seconds=settings.database.connect_timeout_seconds,
        )
    return AsyncInMemoryPersistenceAdapter()


def build_master_data_repo(
    persistence: AsyncInMemoryPersistenceAdapter | AsyncPostgresPersistenceAdapter,
) -> AsyncMasterDataRepositoryPort:
    """Construct matching Master Data CRUD adapter for active persistence backend."""
    if isinstance(persistence, AsyncPostgresPersistenceAdapter):
        return AsyncPostgresMasterDataAdapter(persistence)
    return AsyncInMemoryMasterDataAdapter()


def build_ledger_poster(
    persistence: AsyncInMemoryPersistenceAdapter | AsyncPostgresPersistenceAdapter,
) -> AsyncLedgerPosterPort:
    """Construct Double-Entry Zero-Sum Ledger poster for active persistence backend."""
    if isinstance(persistence, AsyncPostgresPersistenceAdapter):
        return AsyncPostgresLedgerPosterAdapter(persistence)
    return AsyncInMemoryLedgerPosterAdapter()


def build_sync_sink(settings: AppSettings) -> AsyncSyncSinkPort:
    """Select DirectGoogleSheetsSyncAdapter or HttpN8nWebhookAdapter with optional Chat alerts."""
    auto = settings.automation
    if auto.google_sheets_spreadsheet_id and auto.google_sheets_access_token:
        primary: AsyncSyncSinkPort = DirectGoogleSheetsSyncAdapter(
            spreadsheet_id=auto.google_sheets_spreadsheet_id,
            sheet_name=auto.google_sheets_sheet_name,
            access_token=auto.google_sheets_access_token,
            timeout_seconds=auto.timeout_seconds,
            api_base_url=auto.google_sheets_api_base_url,
        )
    else:
        primary = HttpN8nWebhookAdapter(
            approved_sync_url=auto.approved_sync_webhook_url,
            change_request_url=auto.change_request_webhook_url,
            webhook_secret=settings.security.n8n_webhook_secret,
            timeout_seconds=auto.timeout_seconds,
        )
    if auto.chat_provider != "none" and auto.chat_notification_webhook_url.strip():
        notifier = ChatNotificationAdapter(
            provider=auto.chat_provider,
            webhook_url=auto.chat_notification_webhook_url,
            public_portal_url=auto.public_portal_url,
        )
        return CompositeSyncSinkAdapter(primary=primary, notifier=notifier)
    return primary


def build_s3_presigner(settings: AppSettings) -> S3SigV4Presigner | None:
    """Instantiate SigV4 presigner when S3/R2 bucket credentials are configured."""
    st = settings.storage
    if st.s3_endpoint_url and st.s3_bucket and st.s3_access_key_id and st.s3_secret_access_key:
        return S3SigV4Presigner(
            endpoint_url=st.s3_endpoint_url,
            bucket=st.s3_bucket,
            access_key_id=st.s3_access_key_id,
            secret_access_key=st.s3_secret_access_key,
            region=st.s3_region,
        )
    return None


def configure_logging(level: str = "INFO") -> None:
    """Configure structured root logging once per process."""
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
        stream=sys.stdout,
        force=True,
    )


def build_authenticator(settings: AppSettings) -> OidcCompositeAuthenticatorAdapter:
    """Assemble OIDC/SSO authenticator wrapped over static Token/HMAC authenticator."""
    base_auth = TokenHmacAuthenticatorAdapter(
        auth_enabled=settings.security.auth_enabled,
        tokens_json=settings.security.api_auth_tokens_json,
        require_n8n_hmac=settings.security.require_n8n_hmac,
        n8n_webhook_secret=settings.security.n8n_webhook_secret,
        allow_dev_default_tokens=(settings.app.environment == "dev"),
        max_webhook_skew_seconds=settings.security.max_webhook_skew_seconds,
        default_approval_limit_vnd=Decimal(settings.security.default_approval_limit_vnd),
    )
    return OidcCompositeAuthenticatorAdapter(
        fallback=base_auth,
        oidc_enabled=settings.security.oidc_enabled,
        issuer=settings.security.oidc_issuer,
        audience=settings.security.oidc_audience,
        userinfo_url=settings.security.oidc_userinfo_url,
        jwt_hs256_secret=settings.security.oidc_jwt_hs256_secret,
        admin_groups=settings.security.oidc_admin_groups,
        reviewer_groups=settings.security.oidc_reviewer_groups,
        default_approval_limit_vnd=Decimal(settings.security.default_approval_limit_vnd),
    )


def build_storage(settings: AppSettings) -> LocalReceiptStorageAdapter:
    """Instantiate local media storage adapter bounded by settings."""
    return LocalReceiptStorageAdapter(
        root_dir=settings.storage.root_dir,
        max_image_side_px=settings.storage.max_image_side_px,
        max_image_pixels=settings.storage.max_image_pixels,
        max_pdf_pages=settings.storage.max_pdf_pages,
        jpeg_quality=settings.storage.jpeg_quality,
        max_upload_bytes=settings.server.max_upload_bytes,
        allowed_mime_types=settings.server.allowed_mime_types,
    )


def build_policy_engine(settings: AppSettings) -> ExpensePolicyEngine:
    """Instantiate deterministic STP and 2-way pre-spend policy engine."""
    return ExpensePolicyEngine(
        ExpensePolicyConfig(
            auto_approve_enabled=settings.worker.auto_approve_enabled,
            auto_approve_limit_vnd=Decimal(settings.worker.auto_approve_limit_vnd),
            tier1_approval_limit_vnd=Decimal(settings.worker.tier1_approval_limit_vnd),
            prespend_budget_tolerance_ratio=Decimal(
                str(settings.worker.prespend_budget_tolerance_ratio)
            ),
        )
    )


def build_rate_limiter(settings: AppSettings) -> RateLimiterPort:
    """Select PostgreSQL UNLOGGED rate limiter in postgres mode or sliding-window in memory."""
    if settings.database.backend == "postgres" and settings.database.database_url:
        return PostgresUnloggedRateLimiterAdapter(
            dsn=settings.database.database_url,
            enabled=settings.security.rate_limit_enabled,
            window_seconds=settings.security.rate_limit_window_seconds,
        )
    return SlidingWindowRateLimiterAdapter(
        enabled=settings.security.rate_limit_enabled,
        window_seconds=settings.security.rate_limit_window_seconds,
    )


def build_platform_meta(
    settings: AppSettings, service_role: str, active_pipeline: str
) -> dict[str, object]:
    """Assemble sanitized non-secret platform metadata for System Admin Console."""
    return {
        "environment": settings.app.environment,
        "service_role": service_role,
        "active_pipeline": active_pipeline,
        "database_backend": settings.database.backend,
        "storage_backend": settings.storage.backend,
        "config_sha256": settings.config_sha256[:16],
        "prompts_sha256": settings.prompts_sha256[:16],
        "auto_approve_enabled": settings.worker.auto_approve_enabled,
        "auto_approve_limit_vnd": settings.worker.auto_approve_limit_vnd,
        "tier1_approval_limit_vnd": settings.worker.tier1_approval_limit_vnd,
    }
