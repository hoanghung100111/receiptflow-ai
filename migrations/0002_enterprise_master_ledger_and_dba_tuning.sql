-- ReceiptFlow AI v3.x Production DBA Migration (Target: 50,000+ requests)
-- 1) Enterprise Master Data (department, app_user, approval_policy)
-- 2) Immutable Double-Entry Zero-Sum Ledger (ledger_account, ledger_journal, ledger_entry)
-- 3) High-Churn Physical Tuning (HOT Updates fillfactor + table-level Autovacuum)

CREATE TABLE IF NOT EXISTS department (
    department_id UUID PRIMARY KEY,
    department_code VARCHAR(32) UNIQUE NOT NULL,
    department_name VARCHAR(128) NOT NULL,
    monthly_budget_vnd NUMERIC(18, 2) NOT NULL DEFAULT 0 CHECK (monthly_budget_vnd >= 0),
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS app_user (
    user_id UUID PRIMARY KEY,
    email VARCHAR(255) UNIQUE NOT NULL,
    full_name VARCHAR(128) NOT NULL,
    department_id UUID REFERENCES department(department_id) ON DELETE SET NULL,
    role VARCHAR(24) NOT NULL CHECK (role IN ('SUBMITTER', 'REVIEWER', 'ADMIN')),
    approval_limit_vnd NUMERIC(18, 2) NOT NULL DEFAULT 0 CHECK (approval_limit_vnd >= 0),
    manager_user_id UUID REFERENCES app_user(user_id) ON DELETE SET NULL,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_app_user_dept_role
    ON app_user (department_id, role)
    WHERE is_active = TRUE;

CREATE TABLE IF NOT EXISTS approval_policy (
    policy_id UUID PRIMARY KEY,
    department_id UUID REFERENCES department(department_id) ON DELETE CASCADE,
    category_code VARCHAR(64) NOT NULL DEFAULT 'GENERAL',
    min_amount_vnd NUMERIC(18, 2) NOT NULL DEFAULT 0 CHECK (min_amount_vnd >= 0),
    max_amount_vnd NUMERIC(18, 2) CHECK (max_amount_vnd IS NULL OR max_amount_vnd >= min_amount_vnd),
    required_tier SMALLINT NOT NULL DEFAULT 1 CHECK (required_tier IN (1, 2)),
    auto_approve_allowed BOOLEAN NOT NULL DEFAULT FALSE,
    sla_hours INTEGER NOT NULL DEFAULT 24 CHECK (sla_hours > 0),
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_approval_policy_lookup
    ON approval_policy (department_id, category_code, min_amount_vnd)
    WHERE is_active = TRUE;

-- Immutable Double-Entry Ledger (Uber / Brex Zero-Sum Bookkeeping Pattern)
CREATE TABLE IF NOT EXISTS ledger_account (
    account_id UUID PRIMARY KEY,
    account_code VARCHAR(64) UNIQUE NOT NULL,
    account_name VARCHAR(128) NOT NULL,
    account_type VARCHAR(24) NOT NULL
        CHECK (account_type IN ('BUDGET', 'ADVANCE', 'EXPENSE', 'CLEARING')),
    department_id UUID REFERENCES department(department_id) ON DELETE SET NULL,
    owner_user_id UUID REFERENCES app_user(user_id) ON DELETE SET NULL,
    currency VARCHAR(8) NOT NULL DEFAULT 'VND',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS ledger_journal (
    journal_id UUID PRIMARY KEY,
    expense_case_id UUID REFERENCES expense_case(expense_case_id) ON DELETE RESTRICT,
    idempotency_key VARCHAR(128) UNIQUE NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    posted_by_user_id UUID,
    posted_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_ledger_journal_case_fk
    ON ledger_journal (expense_case_id)
    WHERE expense_case_id IS NOT NULL;

CREATE TABLE IF NOT EXISTS ledger_entry (
    entry_id UUID PRIMARY KEY,
    journal_id UUID NOT NULL REFERENCES ledger_journal(journal_id) ON DELETE RESTRICT,
    account_id UUID NOT NULL REFERENCES ledger_account(account_id) ON DELETE RESTRICT,
    debit_vnd NUMERIC(18, 2) NOT NULL DEFAULT 0 CHECK (debit_vnd >= 0),
    credit_vnd NUMERIC(18, 2) NOT NULL DEFAULT 0 CHECK (credit_vnd >= 0),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CHECK ((debit_vnd > 0 AND credit_vnd = 0) OR (credit_vnd > 0 AND debit_vnd = 0))
);

CREATE INDEX IF NOT EXISTS idx_ledger_entry_journal_fk
    ON ledger_entry (journal_id);
CREATE INDEX IF NOT EXISTS idx_ledger_entry_account_created
    ON ledger_entry (account_id, created_at DESC);

-- Zero-Sum Deferred Constraint Trigger: guarantees SUM(debit_vnd) = SUM(credit_vnd) at COMMIT
CREATE OR REPLACE FUNCTION enforce_ledger_journal_zero_sum()
RETURNS TRIGGER AS $$
DECLARE
    v_journal_id UUID;
    v_debit NUMERIC(18, 2);
    v_credit NUMERIC(18, 2);
BEGIN
    v_journal_id := COALESCE(NEW.journal_id, OLD.journal_id);
    SELECT COALESCE(SUM(debit_vnd), 0), COALESCE(SUM(credit_vnd), 0)
    INTO v_debit, v_credit
    FROM ledger_entry
    WHERE journal_id = v_journal_id;

    IF v_debit <> v_credit THEN
        RAISE EXCEPTION 'Ledger journal % violates zero-sum invariant: debit=% credit=%',
            v_journal_id, v_debit, v_credit;
    END IF;
    RETURN NULL;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_ledger_entry_zero_sum ON ledger_entry;
CREATE CONSTRAINT TRIGGER trg_ledger_entry_zero_sum
    AFTER INSERT OR UPDATE OR DELETE ON ledger_entry
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW
    EXECUTE FUNCTION enforce_ledger_journal_zero_sum();

-- High-Churn Queue Physical Tuning (HOT Updates fillfactor + Aggressive Table-Level Autovacuum)
ALTER TABLE job SET (
    fillfactor = 80,
    autovacuum_vacuum_scale_factor = 0.02,
    autovacuum_analyze_scale_factor = 0.01,
    autovacuum_vacuum_cost_limit = 1000
);

ALTER TABLE outbox_event SET (
    fillfactor = 80,
    autovacuum_vacuum_scale_factor = 0.02,
    autovacuum_analyze_scale_factor = 0.01,
    autovacuum_vacuum_cost_limit = 1000
);

ALTER TABLE expense_case SET (
    fillfactor = 90,
    autovacuum_vacuum_scale_factor = 0.05,
    autovacuum_analyze_scale_factor = 0.02
);
