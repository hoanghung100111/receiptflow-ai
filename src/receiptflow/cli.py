"""Command-line entry point parsing arguments before delegating to operations."""

import argparse
import asyncio
import json
import os
import signal
import sys
import time
import urllib.request
import uuid
from collections.abc import Sequence
from pathlib import Path
from typing import cast

import uvicorn

from receiptflow.bootstrap import (
    ApplicationContainer,
    build_application_container,
    configure_logging,
)
from receiptflow.config.loader import SettingsLoader
from receiptflow.operations import (
    BenchmarkPipelineChoice,
    run_dataops_audit,
    run_email_ingestion,
    run_golden_mlops_gate,
    run_live_benchmark,
    run_sroie_import,
)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="receiptflow", description="ReceiptFlow AI CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    serve_cmd = sub.add_parser("serve", help="Run HTTP API, worker, or unified service")
    serve_cmd.add_argument(
        "--role",
        choices=["unified", "api", "worker", "worker-extraction", "worker-outbox"],
        default=None,
    )
    serve_cmd.add_argument("--host", default=None)
    serve_cmd.add_argument("--port", type=int, default=None)

    wrk_cmd = sub.add_parser("worker", help="Run standalone async background worker")
    wrk_cmd.add_argument(
        "--mode",
        choices=["both", "extraction", "outbox"],
        default="both",
    )
    wrk_cmd.add_argument("--once", action="store_true", help="Process one batch then exit")

    hc_cmd = sub.add_parser("healthcheck", help="Verify live API or worker heartbeat health")
    hc_cmd.add_argument(
        "--role",
        choices=["unified", "api", "worker", "worker-extraction", "worker-outbox"],
        default=None,
    )
    hc_cmd.add_argument("--max-age-seconds", type=float, default=35.0)

    audit_cmd = sub.add_parser("dataops-audit", help="Verify dataset manifest integrity")
    audit_cmd.add_argument("--manifest", type=Path, default=None)

    sub.add_parser("mlops-gate", help="Run golden-slice MLOps promotion gate")

    sroie_cmd = sub.add_parser(
        "import-sroie", help="Import jsdnrs/ICDAR2019-SROIE from Hugging Face via HTTPS"
    )
    sroie_cmd.add_argument("--train-limit", type=int, default=60)
    sroie_cmd.add_argument("--test-limit", type=int, default=20)
    sroie_cmd.add_argument("--output", type=Path, default=None)

    bench_cmd = sub.add_parser("benchmark", help="Evaluate AI pipeline A/B/C or Oracle D")
    bench_cmd.add_argument(
        "--pipeline",
        choices=[
            "A_paddle_vl_llm",
            "B_direct_vlm",
            "C_unlimited_ocr_llm",
            "D_oracle_ocr_llm",
        ],
        default="A_paddle_vl_llm",
    )
    bench_cmd.add_argument("--split", choices=["dev", "val", "test", "workflow"], default="val")
    bench_cmd.add_argument("--manifest", type=Path, default=None)
    bench_cmd.add_argument("--unlock-final-test", action="store_true")

    email_cmd = sub.add_parser(
        "ingest-emails", help="Poll AP vendor invoice IMAP inbox and submit ExpenseCases"
    )
    email_cmd.add_argument("--limit", type=int, default=20)
    return parser


def _run_healthcheck(
    role: str,
    max_age_seconds: float,
    *,
    extraction_heartbeat_path: Path,
    outbox_heartbeat_path: Path,
    port: int,
) -> int:
    if role in ("worker", "worker-extraction", "worker-outbox"):
        hb_path = outbox_heartbeat_path if role == "worker-outbox" else extraction_heartbeat_path
        if not hb_path.is_file():
            return 1
        try:
            data = json.loads(hb_path.read_text(encoding="utf-8"))
            age = time.time() - float(data.get("ts", 0.0))
            return 0 if age <= max_age_seconds else 1
        except Exception:
            return 1

    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/health/live", timeout=3) as resp:
            return 0 if resp.status == 200 else 1
    except Exception:
        return 1


async def _run_async_workers(container: ApplicationContainer, mode: str, once: bool) -> int:
    await container.persistence.initialize()
    worker_id = f"wrk-{mode}-{uuid.uuid4().hex[:8]}"
    try:
        if once:
            ext_n = (
                await container.extraction_worker.drain_once(worker_id)
                if mode in ("both", "extraction")
                else 0
            )
            out_n = (
                await container.outbox_worker.drain_once(worker_id)
                if mode in ("both", "outbox")
                else 0
            )
            sys.stdout.write(
                json.dumps({"jobs_processed": ext_n, "outbox_dispatched": out_n}) + "\n"
            )
            return 0

        stop_event = asyncio.Event()
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                loop.add_signal_handler(sig, stop_event.set)
            except NotImplementedError:
                signal.signal(sig, lambda *_: stop_event.set())

        tasks: list[asyncio.Task[None]] = []
        if mode in ("both", "extraction"):
            tasks.append(
                asyncio.create_task(
                    container.extraction_worker.run_forever(
                        worker_id=worker_id, stop_event=stop_event
                    )
                )
            )
        if mode in ("both", "outbox"):
            tasks.append(
                asyncio.create_task(
                    container.outbox_worker.run_forever(worker_id=worker_id, stop_event=stop_event)
                )
            )
        await asyncio.gather(*tasks)
        return 0
    finally:
        await container.persistence.close()


def main(argv: Sequence[str] | None = None) -> int:
    """Parse CLI arguments executing requested ReceiptFlow AI command."""
    args = _build_parser().parse_args(argv)
    settings = SettingsLoader().load()
    if args.command == "healthcheck":
        role = args.role or settings.app.service_role
        return _run_healthcheck(
            role,
            float(args.max_age_seconds),
            extraction_heartbeat_path=settings.worker.extraction_heartbeat_path,
            outbox_heartbeat_path=settings.worker.outbox_heartbeat_path,
            port=settings.server.port,
        )

    configure_logging(settings.app.log_level)

    if args.command == "dataops-audit":
        report = run_dataops_audit(settings, manifest_override=args.manifest)
        sys.stdout.write(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
        return 0

    if args.command == "mlops-gate":
        verdict = run_golden_mlops_gate(settings)
        sys.stdout.write(json.dumps(verdict, indent=2, ensure_ascii=False) + "\n")
        return 0

    if args.command == "import-sroie":
        summary = run_sroie_import(
            settings,
            train_limit=int(args.train_limit),
            test_limit=int(args.test_limit),
            output_manifest_path=args.output,
        )
        sys.stdout.write(json.dumps(summary, indent=2, ensure_ascii=False) + "\n")
        return 0

    if args.command == "benchmark":
        result = run_live_benchmark(
            settings,
            pipeline_code=cast(BenchmarkPipelineChoice, args.pipeline),
            split=str(args.split),
            unlock_final_test=bool(args.unlock_final_test),
            manifest_override=args.manifest,
        )
        sys.stdout.write(json.dumps(result, indent=2, ensure_ascii=False) + "\n")
        return 0

    if args.command == "worker":
        container = build_application_container(settings, role="worker")
        return asyncio.run(_run_async_workers(container, str(args.mode), bool(args.once)))

    if args.command == "ingest-emails":
        host = os.environ.get("IMAP_HOST", "").strip()
        user = os.environ.get("IMAP_USERNAME", "").strip()
        pwd = os.environ.get("IMAP_PASSWORD", "").strip()
        if not host or not user or not pwd:
            sys.stderr.write("IMAP_HOST, IMAP_USERNAME, and IMAP_PASSWORD are required\n")
            return 2
        report = run_email_ingestion(
            settings,
            host=host,
            username=user,
            password=pwd,
            port=int(os.environ.get("IMAP_PORT", "993")),
            mailbox=os.environ.get("IMAP_MAILBOX", "INBOX"),
            limit=int(args.limit),
        )
        sys.stdout.write(json.dumps(report, indent=2) + "\n")
        return 0

    role = args.role or settings.app.service_role
    if role in ("worker", "worker-extraction", "worker-outbox"):
        mode = (
            "extraction"
            if role == "worker-extraction"
            else ("outbox" if role == "worker-outbox" else "both")
        )
        container = build_application_container(settings, role=role)
        return asyncio.run(_run_async_workers(container, mode, once=False))

    container = build_application_container(settings, role=role)
    uvicorn.run(
        container.http_app,
        host=args.host or settings.server.host,
        port=args.port or settings.server.port,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
