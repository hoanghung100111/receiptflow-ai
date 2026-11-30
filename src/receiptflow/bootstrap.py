"""Single composition root wiring Hexagonal ports to concrete adapters across environments."""

import logging
import threading
import uuid
from dataclasses import dataclass
from typing import Literal

from fastapi import FastAPI

from receiptflow.adapters.inbound.http.app_factory import create_http_app
from receiptflow.adapters.inbound.http.cases_router import build_cases_router
from receiptflow.adapters.inbound.http.ops_router import build_ops_router
from receiptflow.adapters.inbound.http.webhooks_router import build_webhooks_router
from receiptflow.adapters.inbound.worker.worker_runner import BackgroundWorkerRunner
from receiptflow.adapters.outbound.ai_cloud.cloud_llm_vlm_adapters import (
    CloudDirectVlmPipelineAdapter,
    CloudStructuredLlmAdapter,
    TwoStageOcrLlmPipelineAdapter,
)
from receiptflow.adapters.outbound.ai_cloud.cloud_ocr_adapters import (
    CloudPaddleOcrVlAdapter,
    CloudUnlimitedOcrAdapter,
)
from receiptflow.adapters.outbound.n8n.http_n8n_dispatcher import HttpN8nWebhookAdapter
from receiptflow.adapters.outbound.persistence.postgres_repository import (
    PostgresPersistenceAdapter,
)
from receiptflow.adapters.outbound.persistence.sqlite_repository import SqlitePersistenceAdapter
from receiptflow.adapters.outbound.storage.local_receipt_storage import (
    LocalReceiptStorageAdapter,
)
from receiptflow.adapters.security.sliding_window_rate_limiter import (
    SlidingWindowRateLimiterAdapter,
)
from receiptflow.adapters.security.token_authenticator import TokenHmacAuthenticatorAdapter
from receiptflow.application.dispatch_outbox import SyncWorkflowUseCase
from receiptflow.application.process_extraction import ProcessExtractionUseCase
from receiptflow.application.review_receipt import ReviewReceiptUseCase
from receiptflow.application.submit_receipt import SubmitReceiptUseCase
from receiptflow.config.settings import AppSettings, ServiceRole
from receiptflow.domain.incident_diagnostician import SloPolicy
from receiptflow.domain.normalization import ReceiptFieldNormalizer
from receiptflow.domain.spatial_layout import SpatialLayoutBuilder
from receiptflow.domain.telemetry_aggregator import TelemetryAggregator
from receiptflow.domain.value_objects import NormalizationLexicon
from receiptflow.domain.verification import ReceiptVerificationService
from receiptflow.ports.ai_extraction import ExtractionPipelinePort
from receiptflow.ports.automation import AutomationWebhookPort
from receiptflow.ports.repositories import (
    CaseRepositoryPort,
    JobQueuePort,
    OutboxRepositoryPort,
)

PipelineCode = Literal["A_paddle_vl_llm", "B_direct_vlm", "C_unlimited_ocr_llm"]


def configure_logging(level_name: str = "INFO") -> None:
    """Configure root structured logging once at process startup."""
    numeric = getattr(logging, level_name.upper(), logging.INFO)
    logging.basicConfig(level=numeric, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)


@dataclass
class ApplicationContainer:
    """Holds wired FastAPI app, worker runner, telemetry, lifecycle hooks."""

    http_app: FastAPI
    worker_runner: BackgroundWorkerRunner
    telemetry: TelemetryAggregator


def build_lexicon(settings: AppSettings) -> NormalizationLexicon:
    """Construct domain NormalizationLexicon from validated settings."""
    return NormalizationLexicon(**settings.lexicon.model_dump())


def build_pipeline_adapter(
    settings: AppSettings, pipeline_code: PipelineCode | None = None
) -> ExtractionPipelinePort:
    """Instantiate Cloud AI extraction pipeline A, B, or C from settings."""
    selected = pipeline_code or settings.pipelines.active_pipeline
    pipes = settings.pipelines
    layout_builder = SpatialLayoutBuilder(y_tolerance_ratio=pipes.spatial_y_tolerance_ratio)

    if selected == "B_direct_vlm":
        return CloudDirectVlmPipelineAdapter(
            prompt_template=settings.prompts["extract_direct_vlm"],
            **pipes.direct_vlm.model_dump(exclude={"seed"}),
        )

    extractor = CloudStructuredLlmAdapter(**pipes.llm_extractor.model_dump(exclude={"max_pixels"}))
    if selected == "C_unlimited_ocr_llm":
        return TwoStageOcrLlmPipelineAdapter(
            pipeline_code="C_unlimited_ocr_llm",
            ocr_engine=CloudUnlimitedOcrAdapter(**pipes.unlimited_ocr.model_dump()),
            extractor=extractor,
            layout_builder=layout_builder,
            prompt_template=settings.prompts["extract_spatial_ocr"],
        )

    return TwoStageOcrLlmPipelineAdapter(
        pipeline_code="A_paddle_vl_llm",
        ocr_engine=CloudPaddleOcrVlAdapter(**pipes.paddle_ocr_vl.model_dump()),
        extractor=extractor,
        layout_builder=layout_builder,
        prompt_template=settings.prompts["extract_spatial_ocr"],
    )


def _build_persistence(
    settings: AppSettings,
) -> tuple[
    CaseRepositoryPort, JobQueuePort, OutboxRepositoryPort, PostgresPersistenceAdapter | None
]:
    if settings.database.backend == "postgres":
        assert settings.database.database_url is not None
        pg = PostgresPersistenceAdapter(
            dsn=settings.database.database_url,
            schema_path=settings.paths.sql_dir / "postgres_schema.sql",
            min_size=settings.database.pool_min_size,
            max_size=settings.database.pool_max_size,
            timeout_seconds=settings.database.connect_timeout_seconds,
        )
        pg.initialize()
        return pg, pg, pg, pg

    sq = SqlitePersistenceAdapter(
        db_path=settings.database.sqlite_path,
        schema_path=settings.paths.sql_dir / "sqlite_schema.sql",
        timeout_seconds=settings.database.connect_timeout_seconds,
    )
    sq.initialize()
    return sq, sq, sq, None


def build_application_container(
    settings: AppSettings,
    *,
    role: ServiceRole | None = None,
    pipeline_override: ExtractionPipelinePort | None = None,
    webhook_override: AutomationWebhookPort | None = None,
) -> ApplicationContainer:
    """Wire complete Hexagonal application container for dev, staging, or production."""
    effective_role = role or settings.app.service_role
    case_repo, job_queue, outbox_repo, pg_handle = _build_persistence(settings)

    storage = LocalReceiptStorageAdapter(
        root_dir=settings.storage.root_dir,
        max_image_side_px=settings.storage.max_image_side_px,
        jpeg_quality=settings.storage.jpeg_quality,
        max_upload_bytes=settings.server.max_upload_bytes,
        allowed_mime_types=settings.server.allowed_mime_types,
    )
    lexicon = build_lexicon(settings)
    normalizer = ReceiptFieldNormalizer(
        lexicon, default_currency=settings.pipelines.default_currency
    )
    verifier = ReceiptVerificationService(
        lexicon, normalizer, min_sharpness_score=settings.storage.min_sharpness_score
    )
    telemetry = TelemetryAggregator(
        long_window_seconds=settings.ops.slo.long_window_seconds,
        short_window_seconds=settings.ops.slo.short_window_seconds,
    )
    pipeline = pipeline_override or build_pipeline_adapter(settings)
    webhook = webhook_override or HttpN8nWebhookAdapter(
        approved_sync_url=settings.automation.approved_sync_webhook_url,
        change_request_url=settings.automation.change_request_webhook_url,
        webhook_secret=settings.security.n8n_webhook_secret,
        timeout_seconds=settings.automation.timeout_seconds,
    )

    submit_uc = SubmitReceiptUseCase(
        repo=case_repo, storage=storage, max_job_attempts=settings.worker.max_job_attempts
    )
    extract_uc = ProcessExtractionUseCase(
        repo=case_repo,
        queue=job_queue,
        storage=storage,
        pipeline=pipeline,
        normalizer=normalizer,
        verifier=verifier,
        telemetry=telemetry,
        prompt_sha256=settings.prompts_sha256,
        config_sha256=settings.config_sha256,
        lease_seconds=settings.worker.job_lease_seconds,
    )
    review_uc = ReviewReceiptUseCase(
        repo=case_repo, telemetry=telemetry, max_outbox_attempts=settings.worker.max_outbox_attempts
    )
    sync_uc = SyncWorkflowUseCase(
        repo=case_repo,
        outbox=outbox_repo,
        webhook=webhook,
        telemetry=telemetry,
        lease_seconds=settings.worker.outbox_lease_seconds,
    )
    worker_runner = BackgroundWorkerRunner(
        extraction_port=extract_uc,
        sync_port=sync_uc,
        outbox_batch_size=settings.worker.outbox_batch_size,
    )

    authenticator = TokenHmacAuthenticatorAdapter(
        auth_enabled=settings.security.auth_enabled,
        tokens_json=settings.security.api_auth_tokens_json,
        require_n8n_hmac=settings.security.require_n8n_hmac,
        n8n_webhook_secret=settings.security.n8n_webhook_secret,
        allow_dev_default_tokens=(settings.app.environment == "dev"),
    )
    rate_limiter = SlidingWindowRateLimiterAdapter(
        enabled=settings.security.rate_limit_enabled,
        window_seconds=settings.security.rate_limit_window_seconds,
    )
    slo_policy = SloPolicy(**settings.ops.slo.model_dump())

    stop_event = threading.Event()
    worker_thread: threading.Thread | None = None

    def _start_hooks() -> None:
        nonlocal worker_thread
        if effective_role == "unified":
            worker_thread = threading.Thread(
                target=worker_runner.run_forever,
                kwargs={
                    "worker_id": f"unified-wrk-{uuid.uuid4().hex[:6]}",
                    "poll_interval_seconds": settings.worker.poll_interval_seconds,
                    "stop_event": stop_event,
                },
                daemon=True,
            )
            worker_thread.start()

    def _stop_hooks() -> None:
        stop_event.set()
        if worker_thread is not None:
            worker_thread.join(timeout=3.0)
        if pg_handle is not None:
            pg_handle.close()

    routers = (
        build_cases_router(
            submission_port=submit_uc,
            review_port=review_uc,
            storage_port=storage,
            authenticator=authenticator,
            rate_limiter=rate_limiter,
            submit_limit_per_min=settings.security.submit_rate_limit_per_minute,
            review_limit_per_min=settings.security.review_rate_limit_per_minute,
        ),
        build_webhooks_router(sync_port=sync_uc, authenticator=authenticator),
        build_ops_router(
            environment=settings.app.environment,
            service_role=effective_role,
            active_pipeline=pipeline.pipeline_code,
            telemetry=telemetry,
            slo_policy=slo_policy,
        ),
    )

    http_app = create_http_app(
        title=settings.app.name,
        cors_origins=settings.server.cors_origins,
        routers=routers,
        web_dir=settings.paths.web_dir,
        on_startup=_start_hooks,
        on_shutdown=_stop_hooks,
    )
    return ApplicationContainer(http_app=http_app, worker_runner=worker_runner, telemetry=telemetry)
