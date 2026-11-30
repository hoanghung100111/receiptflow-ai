CREATE TABLE IF NOT EXISTS expense_case (
    expense_case_id TEXT PRIMARY KEY,
    case_code TEXT UNIQUE NOT NULL,
    submitter_user_id TEXT NOT NULL,
    purpose TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    current_version_number INTEGER NOT NULL DEFAULT 1 CHECK (current_version_number >= 1),
    processing_status TEXT NOT NULL,
    sync_status TEXT NOT NULL DEFAULT 'NOT_APPLICABLE',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_expense_case_submitter
    ON expense_case (submitter_user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_expense_case_status
    ON expense_case (processing_status, created_at ASC);

CREATE TABLE IF NOT EXISTS submission_version (
    submission_version_id TEXT PRIMARY KEY,
    expense_case_id TEXT NOT NULL REFERENCES expense_case(expense_case_id) ON DELETE CASCADE,
    version_number INTEGER NOT NULL CHECK (version_number >= 1),
    storage_key TEXT NOT NULL,
    mime_type TEXT NOT NULL,
    file_size_bytes INTEGER NOT NULL,
    image_sha256 TEXT NOT NULL,
    image_dhash TEXT NOT NULL DEFAULT '',
    sharpness_score DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    is_duplicate_warning BOOLEAN NOT NULL DEFAULT FALSE,
    submitted_at TEXT NOT NULL,
    UNIQUE (expense_case_id, version_number)
);

CREATE INDEX IF NOT EXISTS idx_submission_version_sha256
    ON submission_version (image_sha256);

CREATE TABLE IF NOT EXISTS extraction_run (
    extraction_run_id TEXT PRIMARY KEY,
    submission_version_id TEXT NOT NULL REFERENCES submission_version(submission_version_id) ON DELETE CASCADE,
    pipeline_code TEXT NOT NULL,
    ocr_model_version TEXT NOT NULL,
    llm_model_version TEXT NOT NULL,
    prompt_sha256 TEXT NOT NULL,
    config_sha256 TEXT NOT NULL,
    spatial_text TEXT NOT NULL DEFAULT '',
    seller_raw TEXT,
    seller_normalized TEXT,
    seller_address_raw TEXT,
    seller_address_normalized TEXT,
    timestamp_raw TEXT,
    timestamp_normalized TEXT,
    total_cost_raw TEXT,
    total_cost_normalized NUMERIC(14, 2) CHECK (total_cost_normalized IS NULL OR total_cost_normalized >= 0),
    currency TEXT,
    evidence_json TEXT NOT NULL DEFAULT '{}',
    risk_flags_json TEXT NOT NULL DEFAULT '[]',
    ocr_latency_ms DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    llm_latency_ms DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    total_latency_ms DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    estimated_cost_usd DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    run_status TEXT NOT NULL,
    error_code TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS review_decision (
    review_decision_id TEXT PRIMARY KEY,
    submission_version_id TEXT NOT NULL UNIQUE REFERENCES submission_version(submission_version_id) ON DELETE CASCADE,
    reviewer_user_id TEXT NOT NULL,
    decision_type TEXT NOT NULL,
    seller TEXT,
    seller_address TEXT,
    timestamp TEXT,
    total_cost NUMERIC(14, 2),
    currency TEXT,
    edited_fields_json TEXT NOT NULL DEFAULT '[]',
    change_request_message TEXT,
    decided_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS job (
    job_id TEXT PRIMARY KEY,
    job_type TEXT NOT NULL,
    expense_case_id TEXT NOT NULL REFERENCES expense_case(expense_case_id) ON DELETE CASCADE,
    submission_version_id TEXT NOT NULL UNIQUE REFERENCES submission_version(submission_version_id) ON DELETE CASCADE,
    job_status TEXT NOT NULL,
    attempt_count INTEGER NOT NULL DEFAULT 0,
    max_attempts INTEGER NOT NULL DEFAULT 3,
    available_at TEXT NOT NULL,
    locked_until TEXT,
    locked_by TEXT,
    last_error_code TEXT,
    last_error_message TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_job_claimable
    ON job (job_status, available_at);

CREATE TABLE IF NOT EXISTS outbox_event (
    outbox_event_id TEXT PRIMARY KEY,
    event_type TEXT NOT NULL,
    expense_case_id TEXT NOT NULL REFERENCES expense_case(expense_case_id) ON DELETE CASCADE,
    submission_version_id TEXT NOT NULL,
    idempotency_key TEXT UNIQUE NOT NULL,
    payload_json TEXT NOT NULL,
    event_status TEXT NOT NULL,
    attempt_count INTEGER NOT NULL DEFAULT 0,
    max_attempts INTEGER NOT NULL DEFAULT 5,
    available_at TEXT NOT NULL,
    locked_until TEXT,
    last_error TEXT,
    created_at TEXT NOT NULL,
    dispatched_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_outbox_pending
    ON outbox_event (event_status, available_at);

CREATE TABLE IF NOT EXISTS sync_record (
    sync_record_id TEXT PRIMARY KEY,
    expense_case_id TEXT NOT NULL REFERENCES expense_case(expense_case_id) ON DELETE CASCADE,
    submission_version_id TEXT NOT NULL,
    idempotency_key TEXT UNIQUE NOT NULL,
    target_system TEXT NOT NULL DEFAULT 'GOOGLE_SHEETS',
    external_row_ref TEXT,
    sync_status TEXT NOT NULL,
    n8n_execution_id TEXT,
    error_detail TEXT,
    synced_at TEXT NOT NULL
);
