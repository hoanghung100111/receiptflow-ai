"""Command-line entry point parsing arguments before delegating to operations."""

import argparse
import json
import signal
import sys
import threading
import uuid
from collections.abc import Sequence
from pathlib import Path
from typing import cast

import uvicorn

from receiptflow.bootstrap import build_application_container, configure_logging
from receiptflow.config.loader import SettingsLoader
from receiptflow.operations import (
    BenchmarkPipelineChoice,
    run_dataops_audit,
    run_golden_mlops_gate,
    run_live_benchmark,
    run_sroie_import,
)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="receiptflow", description="ReceiptFlow AI CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    serve_cmd = sub.add_parser("serve", help="Run HTTP API or unified service")
    serve_cmd.add_argument("--role", choices=["unified", "api", "worker"], default=None)
    serve_cmd.add_argument("--host", default=None)
    serve_cmd.add_argument("--port", type=int, default=None)

    wrk_cmd = sub.add_parser("worker", help="Run standalone background extraction worker")
    wrk_cmd.add_argument("--once", action="store_true", help="Process one batch then exit")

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
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Parse CLI arguments executing requested ReceiptFlow AI command."""
    args = _build_parser().parse_args(argv)
    settings = SettingsLoader().load()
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
        worker_id = f"cli-wrk-{uuid.uuid4().hex[:8]}"
        if args.once:
            did_job, sent = container.worker_runner.run_once(worker_id)
            sys.stdout.write(
                json.dumps({"job_processed": did_job, "outbox_dispatched": sent}) + "\n"
            )
            return 0
        stop_event = threading.Event()
        signal.signal(signal.SIGINT, lambda *_: stop_event.set())
        signal.signal(signal.SIGTERM, lambda *_: stop_event.set())
        container.worker_runner.run_forever(
            worker_id=worker_id,
            poll_interval_seconds=settings.worker.poll_interval_seconds,
            stop_event=stop_event,
        )
        return 0

    role = args.role or settings.app.service_role
    if role == "worker":
        container = build_application_container(settings, role="worker")
        stop_ev = threading.Event()
        signal.signal(signal.SIGINT, lambda *_: stop_ev.set())
        signal.signal(signal.SIGTERM, lambda *_: stop_ev.set())
        container.worker_runner.run_forever(
            worker_id=f"srv-wrk-{uuid.uuid4().hex[:8]}",
            poll_interval_seconds=settings.worker.poll_interval_seconds,
            stop_event=stop_ev,
        )
        return 0

    container = build_application_container(settings, role=role)
    uvicorn.run(
        container.http_app,
        host=args.host or settings.server.host,
        port=args.port or settings.server.port,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
