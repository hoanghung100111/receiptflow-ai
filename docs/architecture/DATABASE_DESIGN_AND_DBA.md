# ReceiptFlow AI — Enterprise Database Design & PostgreSQL 16 DBA Blueprint

> **Tham chiếu thực tế:** OpenAI (Single-Primary + Read Replicas), Brex (PostgreSQL WAL → Debezium CDC → Kafka), Stripe / Uber FinTech (Immutable Double-Entry Ledger + Expand-Contract Migrations), GitLab / Notion (PgBouncer Transaction Pooling + Partitioning + Aggressive Autovacuum).

---

## 1. Đánh giá hiện trạng Schema v2.0 & 4 Nâng cấp Trọng yếu cho v3.x

Schema hiện tại ([`migrations/0001_init_v2.sql`](../../migrations/0001_init_v2.sql)) đã đạt chuẩn cao ở tầng OLTP cốt lõi (UUIDv7, `NUMERIC(16,2)`, 4-bucket MIH `BIT(64)`, Keyset Cursor Indexes, `lease_epoch` fencing, Transactional Outbox). Để vận hành thực sự ở quy mô doanh nghiệp đa phòng ban, cần 4 nâng cấp đồng bộ:

1. **Bổ sung tầng Master Data & Dynamic Policy (Thay UUID rời rạc bằng FK chặt):**
   - `department` (Phòng ban / Cost Center + hạn mức ngân sách tháng).
   - `app_user` (Nhân sự đồng bộ từ SSO/OIDC, gắn `department_id`, `role`, `approval_limit_vnd`, `manager_user_id`).
   - `approval_policy` (Ma trận duyệt động theo `department_id × category_code × min_amount_vnd`, hỗ trợ bật/tắt STP tự duyệt trực tiếp trên Portal 3).
2. **Bổ sung Sổ cái kép Bất biến (Double-Entry Ledger — Uber/Brex Pattern):**
   - `ledger_account` (Tài khoản ngân sách phòng ban, Tài khoản tạm ứng nhân viên, Tài khoản chi phí đã duyệt).
   - `ledger_journal` + `ledger_entry` (Mọi bút toán đều **append-only**, tổng `debit = credit` — sai thì ghi bút toán đảo, tuyệt đối không `UPDATE` số tiền).
3. **Tối ưu vật lý cho Bảng Ghi/Xóa liên tục (`job`, `outbox_event`, `audit_event`):**
   - **Table-level Autovacuum** (`autovacuum_vacuum_scale_factor = 0.02`, `fillfactor = 80` cho `job` & `outbox_event` để tận dụng **HOT Updates** — Heap-Only Tuples giảm 60–80% index bloat!).
   - **Monthly Range Partitioning** cho `audit_event` (và lộ trình tách partition cũ sang Parquet/Iceberg sau 180 ngày bằng `DETACH PARTITION`, không `DELETE`).
4. **Hạ tầng DBA Production (`PgBouncer` + `postgresql.conf` + `PITR` + `Read Replica`):**
   - Tách **2 đường kết nối chuẩn**:
     - `DATABASE_POOL_URL` qua **PgBouncer (Transaction Pooling)** cho toàn bộ CRUD API & Worker queries.
     - `DATABASE_DIRECT_URL` (Session-level) **CHỈ dùng cho `LISTEN/NOTIFY` và Migrations** (vì `LISTEN` không chạy được qua PgBouncer Transaction Pooling!).

---

## 2. Sơ đồ Thực thể — Quan hệ (ERD Tổng thể v3.x)

```mermaid
erDiagram
    department ||--o{ app_user : contains
    department ||--o{ approval_policy : governs
    department ||--o{ ledger_account : owns
    app_user ||--o{ expense_report : submits
    app_user ||--o{ expense_case : submits
    expense_report ||--o{ expense_case : groups
    expense_case ||--o{ submission_version : versions
    submission_version ||--|| extraction_run : produces
    submission_version ||--o| review_decision : receives
    expense_case ||--o{ job : queues
    expense_case ||--o{ outbox_event : emits
    expense_case ||--o{ sync_record : reconciles
    expense_case ||--o{ audit_event : trails
    expense_case ||--o{ ledger_journal : posts
    ledger_journal ||--|{ ledger_entry : balances
    ledger_account ||--o{ ledger_entry : tracks
```

---

## 3. Chiến lược Index, HOT Updates & Autovacuum theo Đặc tính từng Bảng

| Nhóm bảng | Đặc tính tải | Chiến lược vật lý PostgreSQL 16 |
|---|---|---|
| `job`, `outbox_event` | **High-Churn Queue** (UPDATE trạng thái liên tục, tạo nhiều dead tuples) | `fillfactor = 80` (bật HOT Update), `autovacuum_vacuum_scale_factor = 0.02`, `autovacuum_vacuum_cost_limit = 1000`, Partial Index chỉ đánh trên `WHERE status IN ('PENDING', 'RUNNING')`. |
| `submission_version`, `extraction_run`, `review_decision` | **Immutable Write-Once** (ghi 1 lần, đọc nhiều) | `fillfactor = 100`, UUIDv7 PK, 4-bucket MIH `BIT(64)` generated columns (`dhash_b0..b3`), Partial Functional Indexes cho Semantic & E-Invoice Dedup. |
| `audit_event` | **Append-Only Phình nhanh** | Range Partition theo tháng (`occurred_at`), lưu giữ nóng 6 tháng trên Postgres, `DETACH PARTITION` → Parquet/Iceberg trên MinIO/S3. |
| `expense_case` | **Core Aggregate** (đọc trang danh sách + lọc hàng đợi duyệt) | Keyset Cursor Index `(created_at DESC, expense_case_id DESC)`, Partial Queue Index `WHERE processing_status = 'READY_FOR_REVIEW'`. |

---

## 4. Kiến trúc Kết nối & Quản trị DBA (Production Topology)

```text
  [API Replicas (x3)]          [Worker Extraction]         [Worker Outbox]
          │                            │                          │
          ├────────────────────────────┴──────────────────────────┤
          │ (Short OLTP Queries — Transaction Pooling)            │ (LISTEN/NOTIFY only)
          ▼                                                       ▼
  ┌─────────────────────┐                                 ┌───────────────────┐
  │ PgBouncer (Port 6432│                                 │ Direct Session    │
  │ pool_mode=transact) │                                 │ Connection (5432) │
  └──────────┬──────────┘                                 └─────────┬─────────┘
             │ (Max 50 physical backends)                           │
             ▼                                                      ▼
  ┌───────────────────────────────────────────────────────────────────────────┐
  │                    PostgreSQL 16 Primary (wal_level=logical)              │
  │  statement_timeout=10s · lock_timeout=2s · idle_in_tx=60s · pg_stat_stmt  │
  └──────┬──────────────────────────────┬──────────────────────────┬──────────┘
         │ Streaming Replication        │ Logical WAL (pgoutput)   │ Continuous WAL
         ▼                              ▼                          ▼
  [Read Replica]                [Debezium CDC -> Kafka]    [pgBackRest -> S3/MinIO]
  (Portal 2 Analytics + dbt)    (Flink / Spark / Airflow)  (PITR RPO ~0s, Object Lock)
```

---

## 5. Cấu hình `postgresql.conf` Chuẩn cho ReceiptFlow AI Production

```ini
# Memory & Checkpoints (tỷ lệ cho node 2GB–4GB RAM, scale tuyến tính theo RAM)
shared_buffers = 512MB
effective_cache_size = 1536MB
work_mem = 16MB
maintenance_work_mem = 128MB
checkpoint_completion_target = 0.9

# Safety Guardrails (bảo vệ OLTP khỏi query treo hoặc lock kéo dài)
statement_timeout = '10s'
lock_timeout = '2s'
idle_in_transaction_session_timeout = '60s'

# CDC & PITR Backup Readiness
wal_level = logical
max_replication_slots = 8
max_wal_senders = 8
wal_compression = zstd

# Observability (bắt buộc bật trên Production)
shared_preload_libraries = 'pg_stat_statements,auto_explain'
auto_explain.log_min_duration = '200ms'
auto_explain.log_analyze = on
log_min_duration_statement = 200
log_lock_waits = on
```

---

## 6. Quy tắc Quản trị Vận hành (DBA Runbook Rules)

1. **Zero-Downtime DDL (Expand-Contract):**
   - Mọi migration tạo index trên bảng đã có dữ liệu **PHẢI** dùng `CREATE INDEX CONCURRENTLY` (chạy ngoài transaction block) kèm `SET lock_timeout = '2s'`.
   - Mọi cột mới đều `NULL`-able ở bước Expand; không bao giờ `DROP COLUMN` hoặc đổi kiểu cột trực tiếp trong 1 lần deploy.
2. **Giám sát XID Wraparound & Bloat:**
   - Cảnh báo Prometheus khi `max(age(datfrozenxid)) > 500_000_000` (WARNING) và `> 1_000_000_000` (PAGE).
   - Giám sát replication slot lag của Debezium (`pg_replication_slots`) để tránh WAL tích tụ đầy ổ đĩa khi Kafka Connect bị tắt quá lâu (`max_slot_wal_keep_size = 4GB`).
3. **Diễn tập khôi phục PITR hằng tuần:**
   - Airflow / Cron tự động khôi phục snapshot `pgBackRest` mới nhất sang 1 container PostgreSQL tạm, chạy `SELECT count(*) FROM expense_case` + kiểm tra cân bằng sổ cái `SUM(debit) = SUM(credit)` rồi báo cáo kết quả.

---

## 7. Hạng mục Triển khai ngay cho Repo `d:\auto-ocr`

1. **Fix ngay 2 lỗi nhỏ phát hiện khi rà soát SQL:**
   - Sửa tên cột `er.risk_flags` và `rd.edited_fields` trong `get_spend_summary()` (`async_postgres_dedup.py`) & `stg_expense_cases.sql` cho khớp 100% với `0001_init_v2.sql` + viết test chạy thật trên PostgreSQL 16 CI!
   - Gộp/thay `0002_semantic_dedup_indexes.sql` (đang trùng index với `0001`) thành **`0002_enterprise_master_data_and_dba_tuning.sql`**: thêm bảng `department`, `app_user`, `approval_policy`, `ledger_account`, `ledger_journal`, `ledger_entry` + `fillfactor=80` & Table-level Autovacuum cho `job` / `outbox_event`!
2. **Thêm `configs/postgres/postgresql.conf` + `PgBouncer` vào `docker/docker-compose.prod.yml`:**
   - Hỗ trợ `DATABASE_URL` (qua PgBouncer `:6432`) và `DATABASE_DIRECT_URL` (cho `LISTEN/NOTIFY` & migrations).
3. **Bổ sung `max_slot_wal_keep_size = 4GB`** vào `docker/docker-compose.de.yml` để chống đầy đĩa khi Debezium ngừng hoạt động.
