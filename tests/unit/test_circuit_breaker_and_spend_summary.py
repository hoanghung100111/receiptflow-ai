"""Unit tests verifying ProviderCircuitBreaker fail-fast transitions and recovery."""

from tests.fakes import FakeExtractionPipelineAdapter

from receiptflow.adapters.outbound.ai_cloud.circuit_breaker import (
    CircuitState,
    ProviderCircuitBreaker,
)
from receiptflow.adapters.outbound.ai_cloud.privacy_gate import (
    FallbackExtractionPipelineAdapter,
)
from receiptflow.domain.exceptions import ExternalDependencyError
from receiptflow.domain.value_objects import PipelineExecutionOutput


class _CountingFailingPipeline(FakeExtractionPipelineAdapter):
    def __init__(self, *, fail: bool = True) -> None:
        super().__init__()
        self.calls = 0
        self.should_fail = fail

    def execute(self, image_bytes: bytes, mime_type: str) -> PipelineExecutionOutput:
        self.calls += 1
        if self.should_fail:
            raise ExternalDependencyError("Upstream 503", retryable=True)
        return super().execute(image_bytes, mime_type)


def test_circuit_breaker_opens_fails_fast_to_fallback_and_recovers() -> None:
    now = [100.0]
    breaker = ProviderCircuitBreaker(
        failure_threshold=2,
        recovery_timeout_seconds=30.0,
        clock=lambda: now[0],
    )
    primary = _CountingFailingPipeline(fail=True)
    fallback = FakeExtractionPipelineAdapter()
    adapter = FallbackExtractionPipelineAdapter(primary, fallback=fallback, circuit_breaker=breaker)

    # First 2 failures trip circuit OPEN while serving via fallback
    adapter.execute(b"img1", "image/jpeg")
    assert breaker.state == CircuitState.CLOSED
    adapter.execute(b"img2", "image/jpeg")
    assert breaker.state == CircuitState.OPEN
    assert primary.calls == 2

    # 3rd call must fail-fast directly to fallback WITHOUT calling primary!
    adapter.execute(b"img3", "image/jpeg")
    assert primary.calls == 2

    # Advance clock past recovery window -> HALF_OPEN -> primary recovers -> CLOSED
    now[0] += 31.0
    assert breaker.state == CircuitState.HALF_OPEN
    primary.should_fail = False
    adapter.execute(b"img4", "image/jpeg")
    assert primary.calls == 3
    assert breaker.state == CircuitState.CLOSED
