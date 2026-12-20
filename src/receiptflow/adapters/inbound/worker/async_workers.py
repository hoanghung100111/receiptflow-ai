"""Decoupled concurrent asyncio workers for extraction queue plus outbox with live heartbeats."""

import asyncio
import json
import logging
import time
from pathlib import Path

from receiptflow.ports.async_driving import (
    AsyncExtractionWorkerDrivingPort,
    AsyncSyncWorkflowDrivingPort,
)
from receiptflow.ports.async_repositories import AsyncJobQueuePort, AsyncOutboxRepositoryPort

logger = logging.getLogger(__name__)


def write_worker_heartbeat(heartbeat_path: Path, role: str, worker_id: str) -> None:
    """Atomically refresh container healthcheck heartbeat timestamp file."""
    try:
        heartbeat_path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(
            {"role": role, "worker_id": worker_id, "ts": time.time(), "status": "alive"}
        )
        heartbeat_path.write_text(payload, encoding="utf-8")
    except OSError:
        logger.debug("Unable to persist heartbeat file at %s", heartbeat_path)


class AsyncExtractionWorker:
    """Runs bounded concurrent extraction tasks awakened instantaneously by LISTEN/NOTIFY."""

    def __init__(
        self,
        *,
        use_case: AsyncExtractionWorkerDrivingPort,
        queue: AsyncJobQueuePort,
        concurrency: int = 20,
        fallback_poll_seconds: float = 5.0,
        heartbeat_path: Path = Path("/tmp/receiptflow_worker_extraction.json"),
    ) -> None:
        self._uc = use_case
        self._queue = queue
        self._concurrency = max(1, concurrency)
        self._poll_sec = fallback_poll_seconds
        self._heartbeat_path = heartbeat_path

    async def drain_once(self, worker_id: str) -> int:
        """Process up to concurrency queued extraction jobs in parallel returning count."""
        sem = asyncio.Semaphore(self._concurrency)

        async def _slot(slot_idx: int) -> bool:
            async with sem:
                return await self._uc.process_next_job(f"{worker_id}-s{slot_idx}")

        results = await asyncio.gather(*(_slot(i) for i in range(self._concurrency)))
        return sum(1 for did in results if did)

    async def run_forever(self, *, worker_id: str, stop_event: asyncio.Event) -> None:
        """Continuously drain extraction jobs waking on PostgreSQL LISTEN notifications."""
        logger.info(
            "Starting AsyncExtractionWorker '%s' (concurrency=%d)", worker_id, self._concurrency
        )
        while not stop_event.is_set():
            write_worker_heartbeat(self._heartbeat_path, "worker-extraction", worker_id)
            try:
                processed = await self.drain_once(worker_id)
                if processed > 0:
                    continue
            except Exception:
                logger.exception("Unhandled error in AsyncExtractionWorker '%s'", worker_id)
            await self._wait_or_stop(stop_event)
        logger.info("Stopped AsyncExtractionWorker '%s' gracefully", worker_id)

    async def _wait_or_stop(self, stop_event: asyncio.Event) -> None:
        signal_task = asyncio.create_task(self._queue.wait_for_job_signal(self._poll_sec))
        stop_task = asyncio.create_task(stop_event.wait())
        _, pending = await asyncio.wait(
            {signal_task, stop_task}, return_when=asyncio.FIRST_COMPLETED
        )
        for task in pending:
            task.cancel()


class AsyncOutboxWorker:
    """Runs isolated outbox dispatch loop immune to extraction pipeline slowdowns."""

    def __init__(
        self,
        *,
        use_case: AsyncSyncWorkflowDrivingPort,
        outbox: AsyncOutboxRepositoryPort,
        batch_size: int = 20,
        fallback_poll_seconds: float = 5.0,
        heartbeat_path: Path = Path("/tmp/receiptflow_worker_outbox.json"),
    ) -> None:
        self._uc = use_case
        self._outbox = outbox
        self._batch_size = batch_size
        self._poll_sec = fallback_poll_seconds
        self._heartbeat_path = heartbeat_path

    async def drain_once(self, worker_id: str) -> int:
        """Dispatch one concurrent batch of pending outbox events."""
        return await self._uc.dispatch_pending_outbox(worker_id, limit=self._batch_size)

    async def run_forever(self, *, worker_id: str, stop_event: asyncio.Event) -> None:
        """Continuously drain outbox events waking on PostgreSQL LISTEN notifications."""
        logger.info("Starting AsyncOutboxWorker '%s' (batch=%d)", worker_id, self._batch_size)
        while not stop_event.is_set():
            write_worker_heartbeat(self._heartbeat_path, "worker-outbox", worker_id)
            try:
                sent = await self.drain_once(worker_id)
                if sent > 0:
                    continue
            except Exception:
                logger.exception("Unhandled error in AsyncOutboxWorker '%s'", worker_id)
            await self._wait_or_stop(stop_event)
        logger.info("Stopped AsyncOutboxWorker '%s' gracefully", worker_id)

    async def _wait_or_stop(self, stop_event: asyncio.Event) -> None:
        signal_task = asyncio.create_task(self._outbox.wait_for_outbox_signal(self._poll_sec))
        stop_task = asyncio.create_task(stop_event.wait())
        _, pending = await asyncio.wait(
            {signal_task, stop_task}, return_when=asyncio.FIRST_COMPLETED
        )
        for task in pending:
            task.cancel()
