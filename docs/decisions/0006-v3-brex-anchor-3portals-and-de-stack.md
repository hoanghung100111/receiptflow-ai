# ADR 0006 — v3.0 Enterprise 3-Portal Architecture & Data Engineering Backbone (Brex Anchor)

- **Status:** Accepted
- **Date:** 2026-12-20

## Context
ReceiptFlow AI v2.0 established a high-reliability async Hexagonal backend (`FastAPI` + `PostgreSQL 16` + `LISTEN/NOTIFY` + `lease_epoch` fencing + Fast-Path GDT XML/QR + OTel/Prometheus). To evolve ReceiptFlow AI into an enterprise internal operations hub supporting recurring cross-department automation and analytical reconciliation without over-engineering the OLTP request path, we need a proven production reference architecture.

## Decision
1. **Anchor Architecture — Brex Engineering Pattern:**
   - Strictly separate **OLTP Serving Plane** (`FastAPI` + `PostgreSQL 16`, `< 200ms` responses) from **Streaming CDC Plane** (`Debezium` reading PostgreSQL WAL → `Kafka/Redpanda`) and **Batch Lakehouse Plane** (`Apache Airflow` orchestrating `Apache Spark` + `dbt` on Parquet/Iceberg).
   - Never execute Spark or Airflow inside synchronous user upload/review requests; never dual-write from application code to Kafka.
2. **Three Role-Gated Enterprise Portals (Segregation of Duties):**
   - **Portal 1 — Employee Portal (`SUBMITTER`+):** Upload receipts (Image/HEIC/PDF/GDT XML), group into Expense Reports, track status, resubmit upon change requests.
   - **Portal 2 — Finance & Approval Portal (`REVIEWER`+):** Unified Approval Inbox, side-by-side image & OCR bounding-box grounding inspector, policy risk flags, claim-to-review locking, inline 4-field correction, spend analytics.
   - **Portal 3 — System & Automation Admin Console (`ADMIN`):** Control-plane visibility over active AI pipeline, config/prompt SHA-256 digests, policy thresholds, extraction job queue & dead-letter inspector, transactional outbox monitor, SRE SLO diagnostics, and DE pipeline status.
3. **Frontend Design System (`DESIGN.md`):**
   - Adopt Ramp's finance design tokens from `VoltAgent/awesome-design-md` (`#ffffff` / `#f4f2f0` surfaces, `#0c0a08` ink, `#dfdddb` hairlines, `#e4f222` primary CTA, `#1a1919` charcoal controls, `tabular-nums`) combined with Google Demolab anti-vibe-code typography and contrast guardrails.

## Consequences
- `UserRole` gains `ADMIN` alongside `SUBMITTER` and `REVIEWER`, preserving strict RBAC enforcement across all endpoints.
- `de/` hosts self-contained, deployable Debezium connector config, Airflow DAGs, PySpark reconciliation job, and dbt models wired via `docker/docker-compose.de.yml`.
- Zero new Python runtime dependencies are added to the core OLTP container image.
