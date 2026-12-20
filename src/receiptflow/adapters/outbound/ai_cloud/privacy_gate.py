"""Privacy-gated plus primary/fallback decorators protecting external Cloud AI calls."""

import asyncio
import logging

from receiptflow.adapters.outbound.ai_cloud.circuit_breaker import ProviderCircuitBreaker
from receiptflow.domain.exceptions import DatasetPolicyViolationError, ExternalDependencyError
from receiptflow.domain.value_objects import PipelineExecutionOutput
from receiptflow.ports.ai_extraction import ExtractionPipelinePort

logger = logging.getLogger(__name__)


class PrivacyGatedPipelineAdapter:
    """Enforces INV-09 blocking external Cloud API transmission when allow_external_api is False."""

    def __init__(
        self,
        inner: ExtractionPipelinePort,
        *,
        is_external_cloud: bool = True,
    ) -> None:
        self._inner = inner
        self._is_external_cloud = is_external_cloud

    @property
    def pipeline_code(self) -> str:
        """Return wrapped pipeline identifier."""
        return self._inner.pipeline_code

    def execute(
        self,
        image_bytes: bytes,
        mime_type: str,
        *,
        allow_external_api: bool = True,
    ) -> PipelineExecutionOutput:
        """Verify external API permission before delegating synchronous extraction."""
        if self._is_external_cloud and not allow_external_api:
            raise DatasetPolicyViolationError(
                f"Blocked external Cloud API call on pipeline '{self.pipeline_code}' "
                "because allow_external_api is False"
            )
        return self._inner.execute(image_bytes, mime_type)

    async def execute_async(
        self,
        image_bytes: bytes,
        mime_type: str,
        *,
        allow_external_api: bool = True,
    ) -> PipelineExecutionOutput:
        """Verify external API permission before non-blocking extraction execution."""
        if self._is_external_cloud and not allow_external_api:
            raise DatasetPolicyViolationError(
                f"Blocked external Cloud API call on pipeline '{self.pipeline_code}' "
                "because allow_external_api is False"
            )
        return await asyncio.to_thread(self._inner.execute, image_bytes, mime_type)


class FallbackExtractionPipelineAdapter:
    """Executes primary extraction pipeline failing over to secondary with circuit breaker."""

    def __init__(
        self,
        primary: ExtractionPipelinePort,
        fallback: ExtractionPipelinePort | None = None,
        circuit_breaker: ProviderCircuitBreaker | None = None,
    ) -> None:
        self._primary = primary
        self._fallback = fallback
        self._breaker = circuit_breaker

    @property
    def pipeline_code(self) -> str:
        """Return primary pipeline identifier."""
        return self._primary.pipeline_code

    def execute(self, image_bytes: bytes, mime_type: str) -> PipelineExecutionOutput:
        """Attempt primary pipeline failing fast via circuit breaker to secondary on outages."""
        if self._breaker is not None and not self._breaker.allow_request():
            if self._fallback is not None:
                logger.warning(
                    "Circuit OPEN for '%s'; failing fast to '%s'",
                    self._primary.pipeline_code,
                    self._fallback.pipeline_code,
                )
                return self._fallback.execute(image_bytes, mime_type)
            raise ExternalDependencyError(
                f"Circuit OPEN for pipeline '{self._primary.pipeline_code}'", retryable=True
            )

        try:
            result = self._primary.execute(image_bytes, mime_type)
        except ExternalDependencyError as exc:
            if exc.retryable and self._breaker is not None:
                self._breaker.record_failure()
            if not exc.retryable or self._fallback is None:
                raise
            logger.warning(
                "Primary pipeline '%s' failed (%s); failing over to '%s'",
                self._primary.pipeline_code,
                exc,
                self._fallback.pipeline_code,
            )
            return self._fallback.execute(image_bytes, mime_type)

        if self._breaker is not None:
            self._breaker.record_success()
        return result
