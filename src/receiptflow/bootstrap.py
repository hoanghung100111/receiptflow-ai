"""Composition root wiring Hexagonal v2.0 async adapters, workers, OTel, FastAPI."""

import asyncio
import uuid
from contextlib import suppress
from dataclasses import dataclass
from decimal import Decimal

from fastapi import FastAPI

from receiptflow.adapter_factories import (
    build_lexicon,
    build_persistence,
    build_pipeline_adapter,
    build_platform_meta,
    build_s3_presigner,
    build_sync_sink,
    configure_logging,
)
from receiptflow.adapters.inbound.http.admin_router import build_admin_router
from receiptflow.adapters.inbound.http.app_factory import create_http_app
from receiptflow.adapters.inbound.http.cases_router import build_cases_router
from receiptflow.adapters.inbound.http.ops_router import build_ops_router
from receiptflow.adapters.inbound.http.webhooks_router import build_webhooks_router
from receiptflow.adapters.inbound.worker.async_workers import (
    AsyncExtractionWorker,
    AsyncOutboxWorker,
)
from receiptflow.adapters.outbound.deterministic.zxing_qr_decoder import (
    CompositeDeterministicParserAdapter,
)
from receiptflow.adapters.outbound.observability.otel_prometheus_telemetry import (
    OtelPrometheusTelemetryAdapter,
)
from receiptflow.adapters.outbound.persistence.async_memory_repository import (
    AsyncInMemoryPersistenceAdapter,
)
from receiptflow.adapters.outbound.persistence.async_postgres_repository import (
    AsyncPostgresPersistenceAdapter,
)
from receiptflow.adapters.outbound.storage.local_receipt_storage import (
    LocalReceiptStorageAdapter,
)
from receiptflow.adapters.security.sliding_window_rate_limiter import (
    SlidingWindowRateLimiterAdapter,
)
from receiptflow.adapters.security.token_authenticator import TokenHmacAuthenticatorAdapter
from receiptflow.application.async_dispatch_outbox import AsyncSyncWorkflowUseCase
from receiptflow.application.async_process_extraction import AsyncProcessExtractionUseCase
from receiptflow.application.async_review_receipt import AsyncReviewReceiptUseCase
from receiptflow.application.async_submit_receipt import AsyncSubmitReceiptUseCase
from receiptflow.config.settings import AppSettings, ServiceRole
from receiptflow.domain.incident_diagnostician import SloPolicy
from receiptflow.domain.normalization import ReceiptFieldNormalizer
from receiptflow.domain.policy_engine import ExpensePolicyConfig, ExpensePolicyEngine
from receiptflow.domain.telemetry_aggregator import TelemetryAggregator
from receiptflow.domain.verification import ReceiptVerificationService
from receiptflow.ports.ai_extraction import ExtractionPipelinePort
from receiptflow.ports.automation import AsyncSyncSinkPort

__all__ = [
    "ApplicationContainer",
    "SyncWorkerBridge",
    "build_application_container",
    "build_lexicon",
    "build_pipeline_adapter",
    "configure_logging",
]


class SyncWorkerBridge:
    """Synchronous drain_once bridge over AsyncExtractionWorker plus AsyncOutboxWorker."""

    def __init__(
        self,
        extraction_worker: AsyncExtractionWorker,
        outbox_worker: AsyncOutboxWorker,
    ) -> None:
        self._ext = extraction_worker
        self._out = outbox_worker

    async def run_once_async(self, worker_id: str) -> tuple[bool, int]:
        """Execute one extraction batch plus one outbox batch asynchronously."""
        ext_count = await self._ext.drain_once(worker_id)
        out_count = await self._out.drain_once(worker_id)
        return ext_count > 0, out_count

    def run_once(self, worker_id: str) -> tuple[bool, int]:
        """Synchronously invoke run_once_async for CLI or TestClient callers."""
        return asyncio.run(self.run_once_async(worker_id))


@dataclass
class ApplicationContainer:
    """Wired Hexagonal v2.0 runtime container holding HTTP app, async workers, telemetry."""

    http_app: FastAPI
    extraction_worker: AsyncExtractionWorker
    outbox_worker: AsyncOutboxWorker
    worker_runner: SyncWorkerBridge
    telemetry: TelemetryAggregator
    otel_telemetry: OtelPrometheusTelemetryAdapter
    persistence: AsyncInMemoryPersistenceAdapter | AsyncPostgresPersistenceAdapter


def build_application_container(
    settings: AppSettings,
    *,
    role: ServiceRole | None = None,
    pipeline_override: ExtractionPipelinePort | None = None,
    webhook_override: AsyncSyncSinkPort | None = None,
) -> ApplicationContainer:
    """Wire complete Hexagonal v2.0 async container for dev, staging, or production."""
    effective_role = role or settings.app.service_role
    persistence = build_persistence(settings)

    storage = LocalReceiptStorageAdapter(
        root_dir=settings.storage.root_dir,
        max_image_side_px=settings.storage.max_image_side_px,
        max_image_pixels=settings.storage.max_image_pixels,
        max_pdf_pages=settings.storage.max_pdf_pages,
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
    policy_engine = ExpensePolicyEngine(
        ExpensePolicyConfig(
            auto_approve_enabled=settings.worker.auto_approve_enabled,
            auto_approve_limit_vnd=Decimal(settings.worker.auto_approve_limit_vnd),
            tier1_approval_limit_vnd=Decimal(settings.worker.tier1_approval_limit_vnd),
        )
    )
    aggregator = TelemetryAggregator(
        long_window_seconds=settings.ops.slo.long_window_seconds,
        short_window_seconds=settings.ops.slo.short_window_seconds,
    )
    otel_telemetry = OtelPrometheusTelemetryAdapter(aggregator=aggregator)
    pipeline = pipeline_override or build_pipeline_adapter(settings)
    sink = webhook_override or build_sync_sink(settings)

    submit_uc = AsyncSubmitReceiptUseCase(
        repo=persistence,
        storage=storage,
        telemetry=otel_telemetry,
        max_job_attempts=settings.worker.max_job_attempts,
    )
    extract_uc = AsyncProcessExtractionUseCase(
        repo=persistence,
        queue=persistence,
        storage=storage,
        pipeline=pipeline,
        normalizer=normalizer,
        verifier=verifier,
        policy_engine=policy_engine,
        prompt_sha256=settings.prompts_sha256,
        config_sha256=settings.config_sha256,
        deterministic_parser=CompositeDeterministicParserAdapter(),
        telemetry=otel_telemetry,
        lease_seconds=settings.worker.job_lease_seconds,
        heartbeat_interval_seconds=settings.worker.heartbeat_interval_seconds,
    )
    review_uc = AsyncReviewReceiptUseCase(
        repo=persistence,
        normalizer=normalizer,
        telemetry=otel_telemetry,
        max_outbox_attempts=settings.worker.max_outbox_attempts,
    )
    sync_uc = AsyncSyncWorkflowUseCase(
        repo=persistence,
        outbox=persistence,
        sink=sink,
        telemetry=otel_telemetry,
        lease_seconds=settings.worker.outbox_lease_seconds,
        concurrency=settings.worker.outbox_concurrency,
    )

    extraction_worker = AsyncExtractionWorker(
        use_case=extract_uc,
        queue=persistence,
        concurrency=settings.worker.extraction_concurrency,
        fallback_poll_seconds=settings.worker.poll_interval_seconds,
        heartbeat_path=settings.worker.extraction_heartbeat_path,
    )
    outbox_worker = AsyncOutboxWorker(
        use_case=sync_uc,
        outbox=persistence,
        batch_size=settings.worker.outbox_batch_size,
        fallback_poll_seconds=settings.worker.poll_interval_seconds,
        heartbeat_path=settings.worker.outbox_heartbeat_path,
    )
    worker_bridge = SyncWorkerBridge(extraction_worker, outbox_worker)

    authenticator = TokenHmacAuthenticatorAdapter(
        auth_enabled=settings.security.auth_enabled,
        tokens_json=settings.security.api_auth_tokens_json,
        require_n8n_hmac=settings.security.require_n8n_hmac,
        n8n_webhook_secret=settings.security.n8n_webhook_secret,
        allow_dev_default_tokens=(settings.app.environment == "dev"),
        max_webhook_skew_seconds=settings.security.max_webhook_skew_seconds,
        default_approval_limit_vnd=Decimal(settings.security.default_approval_limit_vnd),
    )
    rate_limiter = SlidingWindowRateLimiterAdapter(
        enabled=settings.security.rate_limit_enabled,
        window_seconds=settings.security.rate_limit_window_seconds,
    )
    slo_policy = SloPolicy(**settings.ops.slo.model_dump())

    stop_event = asyncio.Event()
    bg_tasks: list[asyncio.Task[None]] = []

    async def _start_hooks() -> None:
        await persistence.initialize()
        if effective_role == "unified":
            wid = f"unified-{uuid.uuid4().hex[:6]}"
            bg_tasks.append(
                asyncio.create_task(
                    extraction_worker.run_forever(worker_id=wid, stop_event=stop_event)
                )
            )
            bg_tasks.append(
                asyncio.create_task(outbox_worker.run_forever(worker_id=wid, stop_event=stop_event))
            )

    async def _stop_hooks() -> None:
        stop_event.set()
        if bg_tasks:
            try:
                await asyncio.wait_for(
                    asyncio.gather(*bg_tasks, return_exceptions=True),
                    timeout=settings.worker.shutdown_grace_seconds,
                )
            except TimeoutError:
                for task in bg_tasks:
                    task.cancel()
                    with suppress(asyncio.CancelledError):
                        await task
        await persistence.close()

    routers = (
        build_cases_router(
            submission_port=submit_uc,
            review_port=review_uc,
            storage_port=storage,
            authenticator=authenticator,
            rate_limiter=rate_limiter,
            submit_limit_per_min=settings.security.submit_rate_limit_per_minute,
            review_limit_per_min=settings.security.review_rate_limit_per_minute,
            max_upload_bytes=settings.server.max_upload_bytes,
            upload_chunk_bytes=settings.server.upload_chunk_bytes,
            media_cache_max_age_seconds=settings.server.media_cache_max_age_seconds,
            presign_ttl_seconds=settings.server.presign_ttl_seconds,
            s3_presigner=build_s3_presigner(settings),
        ),
        build_webhooks_router(sync_port=sync_uc, authenticator=authenticator),
        build_ops_router(
            environment=settings.app.environment,
            service_role=effective_role,
            active_pipeline=pipeline.pipeline_code,
            telemetry_adapter=otel_telemetry,
            slo_policy=slo_policy,
            readiness_check=persistence.ping_ready,
        ),
        build_admin_router(
            authenticator=authenticator,
            repo=persistence,
            job_queue=persistence,
            outbox_repo=persistence,
            telemetry_adapter=otel_telemetry,
            slo_policy=slo_policy,
            platform_meta=build_platform_meta(settings, effective_role, pipeline.pipeline_code),
            drain_workers=worker_bridge.run_once_async,
        ),
    )

    http_app = create_http_app(
        title=settings.app.name,
        cors_origins=settings.server.cors_origins,
        routers=routers,
        web_dir=settings.paths.web_dir,
        on_startup=_start_hooks,
        on_shutdown=_stop_hooks,
        problem_type_base_uri=settings.server.problem_type_base_uri,
        rate_limit_retry_after_seconds=settings.server.rate_limit_retry_after_seconds,
    )
    return ApplicationContainer(
        http_app=http_app,
        extraction_worker=extraction_worker,
        outbox_worker=outbox_worker,
        worker_runner=worker_bridge,
        telemetry=aggregator,
        otel_telemetry=otel_telemetry,
        persistence=persistence,
    )
