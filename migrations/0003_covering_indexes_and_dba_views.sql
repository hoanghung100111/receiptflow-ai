-- ReceiptFlow AI v3.x DBA Covering Indexes, Distributed UNLOGGED Rate-Limit Bucket, & Health Views
-- Designed for 50,000+ requests: Index-Only Scans, zero WAL overhead for rate limits, XID monitoring.

-- 1) Covering & Targeted Indexes for Hot Paths (50k+ reqs)
CREATE INDEX IF NOT EXISTS idx_expense_case_idempotency_cover
    ON expense_case (submitter_user_id, idempotency_key)
    INCLUDE (expense_case_id)
    WHERE idempotency_key IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_expense_case_report_cursor
    ON expense_case (expense_report_id, created_at DESC, expense_case_id DESC)
    WHERE expense_report_id IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_job_status_created_desc
    ON job (created_at DESC)
    INCLUDE (job_status, attempt_count, lease_epoch);

CREATE INDEX IF NOT EXISTS idx_outbox_status_created_desc
    ON outbox_event (created_at DESC)
    INCLUDE (event_type, event_status, attempt_count);

-- 2) Multi-Replica Shared Rate-Limit Table (UNLOGGED = zero WAL overhead, safe across API replicas)
CREATE UNLOGGED TABLE IF NOT EXISTS rate_limit_window (
    bucket_key VARCHAR(160) NOT NULL,
    window_start_epoch BIGINT NOT NULL,
    hit_count INTEGER NOT NULL DEFAULT 1,
    PRIMARY KEY (bucket_key, window_start_epoch)
);

-- 3) Production DBA Observability Views (Autovacuum Bloat, XID Wraparound, Index Usage)
CREATE OR REPLACE VIEW v_dba_table_bloat_and_vacuum AS
SELECT
    schemaname,
    relname AS table_name,
    n_live_tup,
    n_dead_tup,
    ROUND(
        100.0 * n_dead_tup / NULLIF(n_live_tup + n_dead_tup, 0),
        2
    ) AS dead_tuple_pct,
    n_tup_hot_upd,
    last_autovacuum,
    last_autoanalyze
FROM pg_stat_user_tables
ORDER BY n_dead_tup DESC;

CREATE OR REPLACE VIEW v_dba_xid_wraparound_risk AS
SELECT
    datname AS database_name,
    age(datfrozenxid) AS xid_age,
    ROUND(100.0 * age(datfrozenxid) / 2147483647.0, 2) AS wraparound_pct
FROM pg_database
WHERE datname = current_database();

CREATE OR REPLACE VIEW v_dba_index_usage AS
SELECT
    schemaname,
    relname AS table_name,
    indexrelname AS index_name,
    idx_scan,
    idx_tup_read,
    idx_tup_fetch,
    pg_size_pretty(pg_relation_size(indexrelid)) AS index_size
FROM pg_stat_user_indexes
ORDER BY idx_scan ASC, pg_relation_size(indexrelid) DESC;
