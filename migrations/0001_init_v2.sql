-- ReceiptFlow AI v2.0 Production Schema for PostgreSQL 16+
-- Native UUID (RFC 9562 UUIDv7), TIMESTAMPTZ, JSONB, NUMERIC(16,2), BIT(64) Multi-Index Hashing

CREATE TABLE IF NOT EXISTS expense_report (
    expense_report_id UUID PRIMARY KEY,
    report_code VARCHAR(32) UNIQUE NOT NULL,
    submitter_user_id UUID NOT NULL,
    title VARCHAR(255) NOT NULL,
    advance_amount_vnd NUMERIC(16, 2) NOT NULL DEFAULT 0 CHECK (advance_amount_vnd >= 0),
    report_status VARCHAR(24) NOT NULL DEFAULT 'OPEN'
        CHECK (report_status IN ('OPEN', 'SUBMITTED', 'CLOSED')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_expense_report_submitter
    ON expense_report (submitter_user_id, created_at DESC);

CREATE TABLE IF NOT EXISTS expense_case (
    expense_case_id UUID PRIMARY KEY,
    case_code VARCHAR(32) UNIQUE NOT NULL,
    expense_report_id UUID REFERENCES expense_report(expense_report_id) ON DELETE SET NULL,
    submitter_user_id UUID NOT NULL,
    category_code VARCHAR(64) NOT NULL DEFAULT 'GENERAL',
    purpose VARCHAR(255) NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    current_version_number INTEGER NOT NULL DEFAULT 1 CHECK (current_version_number >= 1),
    processing_status VARCHAR(32) NOT NULL CHECK (
        processing_status IN (
            'SUBMITTED', 'EXTRACTING', 'READY_FOR_REVIEW',
            'CHANGES_REQUESTED', 'APPROVED', 'REJECTED',
            'WITHDRAWN', 'EXTRACTION_FAILED'
        )
    ),
    sync_status VARCHAR(24) NOT NULL DEFAULT 'NOT_APPLICABLE' CHECK (
        sync_status IN ('NOT_APPLICABLE', 'PENDING_SYNC', 'SYNCED', 'SYNC_FAILED')
    ),
    required_approval_tier SMALLINT NOT NULL DEFAULT 1 CHECK (required_approval_tier IN (1, 2)),
    claimed_by_user_id UUID,
    claim_expires_at TIMESTAMPTZ,
    idempotency_key VARCHAR(128) UNIQUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_expense_case_submitter_cursor
    ON expense_case (submitter_user_id, created_at DESC, expense_case_id DESC);
CREATE INDEX IF NOT EXISTS idx_expense_case_all_cursor
    ON expense_case (created_at DESC, expense_case_id DESC);
CREATE INDEX IF NOT EXISTS idx_expense_case_review_queue
    ON expense_case (processing_status, required_approval_tier, created_at ASC, expense_case_id ASC)
    WHERE processing_status = 'READY_FOR_REVIEW';

CREATE TABLE IF NOT EXISTS submission_version (
    submission_version_id UUID PRIMARY KEY,
    expense_case_id UUID NOT NULL REFERENCES expense_case(expense_case_id) ON DELETE CASCADE,
    version_number INTEGER NOT NULL CHECK (version_number >= 1),
    source_kind VARCHAR(24) NOT NULL DEFAULT 'IMAGE'
        CHECK (source_kind IN ('IMAGE', 'MULTI_IMAGE', 'PDF', 'EINVOICE_XML')),
    storage_key TEXT NOT NULL,
    attachments_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    mime_type VARCHAR(64) NOT NULL,
    file_size_bytes INTEGER NOT NULL CHECK (file_size_bytes > 0),
    image_sha256 CHAR(64) NOT NULL,
    image_dhash BIT(64),
    dhash_b0 INTEGER GENERATED ALWAYS AS (
        CASE WHEN image_dhash IS NULL THEN NULL
        ELSE (B'0000000000000000' || substring(image_dhash FROM 1 FOR 16))::bit(32)::integer END
    ) STORED,
    dhash_b1 INTEGER GENERATED ALWAYS AS (
        CASE WHEN image_dhash IS NULL THEN NULL
        ELSE (B'0000000000000000' || substring(image_dhash FROM 17 FOR 16))::bit(32)::integer END
    ) STORED,
    dhash_b2 INTEGER GENERATED ALWAYS AS (
        CASE WHEN image_dhash IS NULL THEN NULL
        ELSE (B'0000000000000000' || substring(image_dhash FROM 33 FOR 16))::bit(32)::integer END
    ) STORED,
    dhash_b3 INTEGER GENERATED ALWAYS AS (
        CASE WHEN image_dhash IS NULL THEN NULL
        ELSE (B'0000000000000000' || substring(image_dhash FROM 49 FOR 16))::bit(32)::integer END
    ) STORED,
    sharpness_score DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    allow_external_api BOOLEAN NOT NULL DEFAULT TRUE,
    is_duplicate_warning BOOLEAN NOT NULL DEFAULT FALSE,
    duplicate_of_version_id UUID REFERENCES submission_version(submission_version_id) ON DELETE SET NULL,
    submitted_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (expense_case_id, version_number)
);

CREATE INDEX IF NOT EXISTS idx_submission_version_sha256
    ON submission_version (image_sha256);
CREATE INDEX IF NOT EXISTS idx_submission_version_dhash_b0
    ON submission_version (dhash_b0) WHERE dhash_b0 IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_submission_version_dhash_b1
    ON submission_version (dhash_b1) WHERE dhash_b1 IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_submission_version_dhash_b2
    ON submission_version (dhash_b2) WHERE dhash_b2 IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_submission_version_dhash_b3
    ON submission_version (dhash_b3) WHERE dhash_b3 IS NOT NULL;

CREATE TABLE IF NOT EXISTS extraction_run (
    extraction_run_id UUID PRIMARY KEY,
    submission_version_id UUID NOT NULL UNIQUE REFERENCES submission_version(submission_version_id) ON DELETE CASCADE,
    pipeline_code VARCHAR(32) NOT NULL,
    ocr_model_version VARCHAR(128) NOT NULL,
    llm_model_version VARCHAR(128) NOT NULL,
    prompt_sha256 CHAR(64) NOT NULL,
    config_sha256 CHAR(64) NOT NULL,
    spatial_text TEXT NOT NULL DEFAULT '',
    seller_raw TEXT,
    seller_normalized TEXT,
    seller_address_raw TEXT,
    seller_address_normalized TEXT,
    timestamp_raw TEXT,
    timestamp_normalized TEXT,
    receipt_date DATE,
    total_cost_raw TEXT,
    total_cost_normalized NUMERIC(16, 2) CHECK (total_cost_normalized IS NULL OR total_cost_normalized >= 0),
    currency VARCHAR(8),
    seller_tax_id VARCHAR(32),
    invoice_number VARCHAR(64),
    tax_authority_code VARCHAR(64),
    subtotal_amount NUMERIC(16, 2),
    discount_amount NUMERIC(16, 2),
    tax_amount NUMERIC(16, 2),
    exchange_rate_to_vnd NUMERIC(16, 6) NOT NULL DEFAULT 1.0,
    base_total_cost_vnd NUMERIC(16, 2),
    evidence_map JSONB NOT NULL DEFAULT '{}'::jsonb,
    risk_flags JSONB NOT NULL DEFAULT '[]'::jsonb,
    candidate_amounts JSONB NOT NULL DEFAULT '[]'::jsonb,
    preprocess_latency_ms DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    ocr_latency_ms DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    llm_latency_ms DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    total_latency_ms DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    input_tokens INTEGER NOT NULL DEFAULT 0,
    output_tokens INTEGER NOT NULL DEFAULT 0,
    estimated_cost_usd NUMERIC(12, 6) NOT NULL DEFAULT 0.0,
    run_status VARCHAR(24) NOT NULL CHECK (run_status IN ('SUCCEEDED', 'FAILED')),
    error_code VARCHAR(64),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_extraction_einvoice_dedup
    ON extraction_run (seller_tax_id, invoice_number)
    WHERE seller_tax_id IS NOT NULL AND invoice_number IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_extraction_semantic_dedup
    ON extraction_run (lower(seller_normalized), receipt_date, total_cost_normalized)
    WHERE seller_normalized IS NOT NULL AND receipt_date IS NOT NULL AND total_cost_normalized IS NOT NULL;

CREATE TABLE IF NOT EXISTS review_decision (
    review_decision_id UUID PRIMARY KEY,
    submission_version_id UUID NOT NULL UNIQUE REFERENCES submission_version(submission_version_id) ON DELETE CASCADE,
    reviewer_user_id UUID,
    decision_type VARCHAR(24) NOT NULL
        CHECK (decision_type IN ('APPROVE', 'AUTO_APPROVE', 'REQUEST_CHANGES', 'REJECT')),
    seller TEXT,
    seller_address TEXT,
    timestamp TEXT,
    total_cost NUMERIC(16, 2),
    currency VARCHAR(8),
    exchange_rate_to_vnd NUMERIC(16, 6) NOT NULL DEFAULT 1.0,
    base_total_cost_vnd NUMERIC(16, 2),
    seller_tax_id VARCHAR(32),
    invoice_number VARCHAR(64),
    tax_amount NUMERIC(16, 2),
    edited_fields JSONB NOT NULL DEFAULT '[]'::jsonb,
    change_request_message TEXT,
    decided_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS job (
    job_id UUID PRIMARY KEY,
    job_type VARCHAR(32) NOT NULL DEFAULT 'RUN_EXTRACTION',
    expense_case_id UUID NOT NULL REFERENCES expense_case(expense_case_id) ON DELETE CASCADE,
    submission_version_id UUID NOT NULL UNIQUE REFERENCES submission_version(submission_version_id) ON DELETE CASCADE,
    job_status VARCHAR(24) NOT NULL CHECK (job_status IN ('PENDING', 'RUNNING', 'SUCCEEDED', 'DEAD_LETTER')),
    attempt_count INTEGER NOT NULL DEFAULT 0,
    max_attempts INTEGER NOT NULL DEFAULT 3,
    lease_epoch BIGINT NOT NULL DEFAULT 0,
    next_poll_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    available_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    locked_until TIMESTAMPTZ,
    locked_by VARCHAR(64),
    checkpoint_json JSONB,
    trace_parent VARCHAR(128),
    last_error_code VARCHAR(64),
    last_error_message TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_job_claimable_partial
    ON job (next_poll_at ASC)
    WHERE job_status IN ('PENDING', 'RUNNING');
CREATE INDEX IF NOT EXISTS idx_job_case_fk ON job (expense_case_id);

CREATE TABLE IF NOT EXISTS outbox_event (
    outbox_event_id UUID PRIMARY KEY,
    event_type VARCHAR(48) NOT NULL,
    expense_case_id UUID NOT NULL REFERENCES expense_case(expense_case_id) ON DELETE CASCADE,
    submission_version_id UUID NOT NULL REFERENCES submission_version(submission_version_id) ON DELETE CASCADE,
    idempotency_key VARCHAR(128) UNIQUE NOT NULL,
    payload JSONB NOT NULL,
    event_status VARCHAR(24) NOT NULL CHECK (event_status IN ('PENDING', 'RUNNING', 'DISPATCHED', 'FAILED')),
    attempt_count INTEGER NOT NULL DEFAULT 0,
    max_attempts INTEGER NOT NULL DEFAULT 5,
    lease_epoch BIGINT NOT NULL DEFAULT 0,
    next_poll_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    available_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    locked_until TIMESTAMPTZ,
    locked_by VARCHAR(64),
    trace_parent VARCHAR(128),
    last_error TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    dispatched_at TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS idx_outbox_claimable_partial
    ON outbox_event (next_poll_at ASC)
    WHERE event_status IN ('PENDING', 'RUNNING');
CREATE INDEX IF NOT EXISTS idx_outbox_case_fk ON outbox_event (expense_case_id);

CREATE TABLE IF NOT EXISTS sync_record (
    sync_record_id UUID PRIMARY KEY,
    expense_case_id UUID NOT NULL REFERENCES expense_case(expense_case_id) ON DELETE CASCADE,
    submission_version_id UUID NOT NULL REFERENCES submission_version(submission_version_id) ON DELETE CASCADE,
    idempotency_key VARCHAR(128) UNIQUE NOT NULL,
    target_system VARCHAR(32) NOT NULL DEFAULT 'GOOGLE_SHEETS',
    external_row_ref VARCHAR(128),
    sync_status VARCHAR(24) NOT NULL CHECK (sync_status IN ('SYNCED', 'SYNC_FAILED')),
    n8n_execution_id VARCHAR(128),
    error_detail TEXT,
    synced_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (expense_case_id, target_system)
);

CREATE INDEX IF NOT EXISTS idx_sync_record_case_fk ON sync_record (expense_case_id);

CREATE TABLE IF NOT EXISTS audit_event (
    audit_event_id UUID PRIMARY KEY,
    expense_case_id UUID NOT NULL REFERENCES expense_case(expense_case_id) ON DELETE CASCADE,
    actor_user_id UUID,
    actor_role VARCHAR(24) NOT NULL,
    action_name VARCHAR(48) NOT NULL,
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    occurred_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_audit_event_case_fk
    ON audit_event (expense_case_id, occurred_at ASC);
