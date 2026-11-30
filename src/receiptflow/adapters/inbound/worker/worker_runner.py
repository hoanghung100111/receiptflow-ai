"""Graceful background worker loop draining extraction queue plus transactional outbox."""

import logging
import threading

from receiptflow.ports.driving import ExtractionWorkerDrivingPort, SyncWorkflowDrivingPort

logger = logging.getLogger(__name__)


class BackgroundWorkerRunner:
    """Drives background extraction jobs plus n8n outbox delivery."""

    def __init__(
        self,
        *,
        extraction_port: ExtractionWorkerDrivingPort,
        sync_port: SyncWorkflowDrivingPort,
        outbox_batch_size: int = 20,
    ) -> None:
        self._extraction = extraction_port
        self._sync = sync_port
        self._outbox_batch = outbox_batch_size

    def run_once(self, worker_id: str) -> tuple[bool, int]:
        """Execute at most one extraction job plus one outbox batch returning counts."""
        job_processed = self._extraction.process_next_job(worker_id)
        dispatched = self._sync.dispatch_pending_outbox(limit=self._outbox_batch)
        return job_processed, dispatched

    def run_forever(
        self,
        *,
        worker_id: str,
        poll_interval_seconds: float,
        stop_event: threading.Event,
    ) -> None:
        """Continuously poll queues until stop_event is signaled."""
        logger.info(
            "Starting ReceiptFlow worker '%s' (poll=%.2fs)", worker_id, poll_interval_seconds
        )
        while not stop_event.is_set():
            try:
                did_job, sent_events = self.run_once(worker_id)
                if did_job or sent_events > 0:
                    continue
            except Exception:
                logger.exception("Unhandled error inside worker '%s' poll iteration", worker_id)
            stop_event.wait(timeout=poll_interval_seconds)
        logger.info("Stopped ReceiptFlow worker '%s' gracefully", worker_id)
