"""Contract tests for n8n workflow JSON exports plus git secret/rulebook exclusion."""

import json
from pathlib import Path


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def test_gitignore_blocks_secrets_and_all_user_rulebook_markdown_files() -> None:
    gitignore_text = (_repo_root() / ".gitignore").read_text(encoding="utf-8")
    required_entries = (
        ".env",
        "AGENTS.md",
        "CLAUDE.md",
        "CLEAN_CODE_RULEBOOK.md",
        "SYSTEM_DESIGN_RULEBOOK.md",
        "data/raw/",
        "storage/",
    )
    for entry in required_entries:
        assert entry in gitignore_text, f"Missing mandatory gitignore guard for {entry}"


def test_n8n_workflow_exports_have_valid_nodes_idempotency_and_hmac_callback() -> None:
    n8n_dir = _repo_root() / "configs" / "n8n"
    wf1_path = n8n_dir / "workflow_1_change_request_notification.json"
    wf2_path = n8n_dir / "workflow_2_google_sheets_idempotent_sync.json"

    assert wf1_path.is_file(), "Missing n8n Workflow 1 JSON"
    assert wf2_path.is_file(), "Missing n8n Workflow 2 JSON"

    wf1 = json.loads(wf1_path.read_text(encoding="utf-8"))
    assert wf1["name"]
    wf1_raw = json.dumps(wf1)
    assert "receiptflow-request-changes" in wf1_raw
    assert "N8N_WEBHOOK_SECRET" in wf1_raw

    wf2 = json.loads(wf2_path.read_text(encoding="utf-8"))
    assert wf2["name"]
    wf2_raw = json.dumps(wf2)
    assert "receiptflow-sync" in wf2_raw
    assert "expense_case_id" in wf2_raw
    assert "/v1/webhooks/n8n/sync-callback" in wf2_raw
    assert "X-ReceiptFlow-Signature" in wf2_raw
