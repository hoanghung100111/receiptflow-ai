# ReceiptFlow AI

**Receipt information extraction and human-in-the-loop expense workflow automation.**

[Tiếng Việt](./README.vi.md) · English

![Python](https://img.shields.io/badge/python-3.12-blue)
![Architecture](https://img.shields.io/badge/architecture-hexagonal-informational)
![Package manager](https://img.shields.io/badge/deps-uv-purple)
![Type checked](https://img.shields.io/badge/mypy-strict-success)
![Coverage](https://img.shields.io/badge/coverage-85.65%25-success)
![Dataset](https://img.shields.io/badge/dataset-ICDAR2019--SROIE%20(CC%20BY%204.0)-orange)

> [!IMPORTANT]
> **Project status: engineering MVP, model benchmark not yet run.**
> The system, the data pipeline, the evaluation harness and the quality gates are built and tested.
> **No accuracy, latency or cost numbers for the Cloud OCR/LLM/VLM pipelines have been measured yet**, because those runs need paid API keys.
> Every number in this document was produced by a real command on the development machine. Anything not measured is marked *not run*.

---

## Table of contents

1. [What this project does](#1-what-this-project-does)
2. [Scope and language disclaimer](#2-scope-and-language-disclaimer)
3. [Dataset and citation](#3-dataset-and-citation)
4. [Benchmark: what has and has not been measured](#4-benchmark-what-has-and-has-not-been-measured)
5. [System architecture](#5-system-architecture)
6. [AI extraction pipelines](#6-ai-extraction-pipelines)
7. [Business workflow and data model](#7-business-workflow-and-data-model)
8. [Repository layout](#8-repository-layout)
9. [Quick start (local, no Docker, no GPU)](#9-quick-start-local-no-docker-no-gpu)
10. [Configuration and environments](#10-configuration-and-environments)
11. [CLI reference](#11-cli-reference)
12. [HTTP API reference](#12-http-api-reference)
13. [n8n and Google Sheets integration](#13-n8n-and-google-sheets-integration)
14. [Docker deployment: dev, staging, production](#14-docker-deployment-dev-staging-production)
15. [DataOps, MLOps and AIOps](#15-dataops-mlops-and-aiops)
16. [Testing and quality gates](#16-testing-and-quality-gates)
17. [CI/CD](#17-cicd)
18. [Security and data handling](#18-security-and-data-handling)
19. [Known limitations and open items](#19-known-limitations-and-open-items)
20. [Roadmap](#20-roadmap)
21. [References](#21-references)
22. [License and attribution](#22-license-and-attribution)

---

## 1. What this project does

A small company's employees photograph receipts after spending money. Someone then has to read each photo, type the details into a spreadsheet, and ask for a better photo when one is blurry. ReceiptFlow AI automates the reading and the routing, while a human still approves every record.

The project has two parts that are designed together:

| Part | What it does | Who cares most |
|---|---|---|
| **AI extraction** | Reads a receipt image and extracts four fields: `seller`, `seller_address`, `timestamp`, `total_cost` (plus `currency`). Compares four pipeline designs on the same data, with the same metrics. | AI Engineer roles |
| **Workflow automation** | Submission, versioned re-submission, reviewer approval or change request, and idempotent sync to Google Sheets through n8n. | AI Automation roles |

**End-to-end example**

1. An employee uploads a receipt with a purpose ("Team supplies"). The API returns `202 Accepted` immediately and creates `ExpenseCase` version 1.
2. A background worker calls the Cloud OCR and LLM APIs, normalizes the fields, and flags risks such as `AMBIGUOUS_AMOUNT` or `LOW_IMAGE_CLARITY`.
3. A reviewer sees the image next to the extracted fields. Each field links back to the exact OCR line (`[L05]`) it came from.
4. The reviewer either approves (corrected values are saved) or requests a new photo.
5. n8n either writes one row to Google Sheets (keyed by `expense_case_id`, so retries never create duplicates) or notifies the employee.
6. A re-upload becomes version 2 of the same case. Version 1 and its history are kept.

---

## 2. Scope and language disclaimer

> [!WARNING]
> The primary benchmark dataset, **ICDAR2019-SROIE, contains English-language receipts from Malaysia** (currency MYR).
> Results on SROIE describe performance **on SROIE only**. They must **not** be presented as evidence of accuracy on Vietnamese receipts.

| In scope (MVP) | Out of scope |
|---|---|
| One retail receipt image per submission | Multi-page VAT invoices, PDF e-invoices |
| Four fields: seller, address, date/time, total | Line-item (SKU) extraction |
| 100 % human review before sync | Auto-approval without a human |
| Google Sheets as the target system | ERP integration (SAP, MISA, Odoo) |
| Normalization rules for MYR (`60.30`) and VND (`185.000đ`) | Tax or accounting compliance checks |

Vietnamese support exists at the **normalization and workflow level** (number formats, keywords, UI text). A Vietnamese **accuracy claim** requires a separately labelled Vietnamese dataset, such as MC-OCR, under a valid usage agreement. See [Section 3.3](#33-vietnamese-data-mc-ocr).

---

## 3. Dataset and citation

### 3.1 Primary dataset: ICDAR2019-SROIE

| Property | Value |
|---|---|
| Source used | Hugging Face mirror [`jsdnrs/ICDAR2019-SROIE`](https://huggingface.co/datasets/jsdnrs/ICDAR2019-SROIE) |
| License (as declared on the dataset card) | **CC BY 4.0** |
| Size | 987 scanned receipts: 626 `train` + 361 `test` |
| Fields per sample | `image`, `key`, `image_size`, `entities{company, date, address, total}`, `words[]`, `bboxes[]` |
| Language / currency | English (Malaysia) / MYR |
| Verified locally | Yes. All 987 images and labels were downloaded and audited on 2026-11-30 (see [Section 4.1](#41-measured-dataset-and-data-quality)). |

**Field mapping**

| SROIE `entities` | ReceiptFlow field | Normalization applied |
|---|---|---|
| `company` | `seller` | Whitespace collapsed; lower-cased for exact-match scoring |
| `address` | `seller_address` | Whitespace collapsed |
| `date` | `timestamp` | Parsed to ISO-8601 (`12-01-19` → `2019-01-12`, `25 DEC 2018` → `2018-12-25`) |
| `total` | `total_cost` | Parsed to exact `Decimal` (`"60.30"` → `Decimal("60.30")`), currency `MYR` |

The `words` and `bboxes` columns are kept as `oracle_ocr_lines`. They power **Pipeline D**, which isolates LLM errors from OCR errors (see [Section 6](#6-ai-extraction-pipelines)).

**Please cite the original competition if you use these results:**

```bibtex
@inproceedings{huang2019icdar,
  title     = {ICDAR2019 Competition on Scanned Receipt OCR and Information Extraction},
  author    = {Huang, Zheng and Chen, Kai and He, Jianhua and Bai, Xiang and
               Karatzas, Dimosthenis and Lu, Shijian and Jawahar, C. V.},
  booktitle = {2019 International Conference on Document Analysis and Recognition (ICDAR)},
  pages     = {1516--1520},
  year      = {2019}
}
```

### 3.2 How the data is split (no leakage)

The importer (`receiptflow import-sroie`) builds a governed JSONL manifest:

- **`test` (361)** is the original ICDAR 2019 test split. It is **locked**: every benchmark command refuses it unless `--unlock-final-test` is passed. It must not be used to tune prompts or choose a model.
- **`train` (626)** is split into **`dev`** and **`val`** by **merchant group**. Branches of the same chain (for example every `MR D.I.Y. ... SDN BHD`) get the same `group_id` and always land in the same split. The split is a deterministic hash of the group, so it is reproducible.
- `DataQualityAuditor` rejects a manifest if any `group_id` appears in more than one split, if IDs are duplicated, or if SHA-256 digests are malformed.

### 3.3 Vietnamese data: MC-OCR

[MC-OCR 2021](https://www.rivf2021-mc-ocr.vietnlp.com/dataset) (mobile-captured Vietnamese receipts with the same four fields) is the intended Vietnamese benchmark. It is **not included**:

- The official site requires registration and a usage agreement.
- Hugging Face copies inspected on 2026-11-30 either contain only CSV labels (no images), contain only cropped text boxes, or show schema errors. One community copy's validation CSV contains placeholder labels (`"abc abc abc"`).

`data/manifests/mc_ocr_manifest.jsonl` in this repo is a **6-record synthetic fixture** with fake SHA-256 values. It exists only so tests can exercise Vietnamese formats. **It is not MC-OCR data and must not be used for reporting.**

If you obtain MC-OCR legitimately, cite:

> Vu, X.-S., Bui, Q.-A., Nguyen, N.-V., Nguyen, T. T. H., & Vu, T. (2021). *MC-OCR Challenge: Mobile-Captured Image Document Recognition for Vietnamese Receipts.* RIVF 2021.

### 3.4 What is committed to Git

| Path | Committed? | Content |
|---|---|---|
| `data/manifests/sroie_manifest.jsonl` | Yes | 20 SROIE label records (text only, CC BY 4.0, attributed above) |
| `data/manifests/golden_eval_cases.json` | Yes | 4 hand-written regression cases (2 SROIE-style, 2 Vietnamese) |
| `data/manifests/mc_ocr_manifest.jsonl` | Yes | Synthetic fixture (see 3.3) |
| `data/raw/` (images) | **No** (git-ignored) | Re-download with `import-sroie` |
| `data/processed/` (full 987 manifest) | **No** (git-ignored) | Re-generate with `import-sroie` |

---

## 4. Benchmark: what has and has not been measured

### 4.1 Measured: dataset and data quality

Command: `uv run receiptflow dataops-audit --manifest data/processed/sroie_full_987_manifest.jsonl` (2026-11-30)

| Metric | Value |
|---|---|
| Total records | **987** |
| `dev` / `val` / `test` | **488 / 138 / 361** |
| Source | `icdar2019_sroie`: 987 |
| Merchant-group leakage across splits | **0** |
| Samples blocked from external APIs | 0 (CC BY 4.0 permits it) |
| Manifest SHA-256 | `c1841f5a1ab6e4c1da3a9c487677dea5a4ef92cbfca1af3f6c90d78e8525511c` |

### 4.2 Measured: golden-slice regression gate (logic, not a model)

Command: `uv run receiptflow mlops-gate`

> [!NOTE]
> This gate runs **pre-written predictions** from `golden_eval_cases.json` through the real normalization, verification and scoring code.
> It shows that **the evaluation logic is correct** (decimal parsing, date parsing, null abstention, CER). It says **nothing about how accurate any OCR or LLM model is.**

| Check | Result |
|---|---|
| Cases | 4 (MYR `60.30`, 2-digit-year date, VND `185.000đ`, unreadable total that must be `null`) |
| Seller CER / exact match | 0.0 / 1.0 |
| Timestamp exact match | 1.0 |
| Total-cost exact match | 1.0 |
| Decision | `PROMOTE` (4/4 ML Test Score pillars) |

### 4.3 Not run yet: model accuracy, latency and cost

The harness is ready. Results will be filled in after running it with real API keys on the `val` split, and once on the locked `test` split for the final report.

| Pipeline | Seller CER ↓ | Seller EM ↑ | Date EM ↑ | Total EM ↑ | Doc EM ↑ | Fail % ↓ | P50 ms | P95 ms | USD / 100 receipts |
|---|---|---|---|---|---|---|---|---|---|
| A · PaddleOCR-VL → LLM | *not run* | *not run* | *not run* | *not run* | *not run* | *not run* | *not run* | *not run* | *not run* |
| B · Direct VLM | *not run* | *not run* | *not run* | *not run* | *not run* | *not run* | *not run* | *not run* | *not run* |
| C · Unlimited-OCR → LLM | *not run* | *not run* | *not run* | *not run* | *not run* | *not run* | *not run* | *not run* | *not run* |
| D · Oracle OCR → LLM (ablation) | *not run* | *not run* | *not run* | *not run* | *not run* | *not run* | *not run* | *not run* | *not run* |

**How to reproduce** (after adding keys to `.env`):

```powershell
uv run receiptflow benchmark --pipeline A_paddle_vl_llm --split val --manifest data/processed/sroie_full_987_manifest.jsonl
uv run receiptflow benchmark --pipeline D_oracle_ocr_llm --split val --manifest data/processed/sroie_full_987_manifest.jsonl
# final report only, once the configuration is frozen:
uv run receiptflow benchmark --pipeline A_paddle_vl_llm --split test --unlock-final-test --manifest data/processed/sroie_full_987_manifest.jsonl
```

When you report results, always state: model names and versions, `prompt_sha256`, `config_sha256`, the manifest SHA-256, split, sample count, image size limit, and concurrency. Report a confidence interval when the sample is small; the gate already computes a bootstrap 95 % CI for total-cost accuracy.

**Metric definitions**

| Metric | Definition |
|---|---|
| CER | Levenshtein edit distance ÷ reference length, after `strip().lower()`, capped at 1.0 |
| Field exact match | Normalized prediction equals normalized reference. If the reference is absent or unreadable, the only correct answer is `null`. |
| Total exact match | Exact `Decimal` equality after normalization. One wrong digit counts as wrong. |
| Document exact match | Seller, date and total are all correct for that receipt |
| Failure ratio | Share of receipts with no valid structured output |
| P50 / P95 | Percentile of end-to-end pipeline latency, per receipt |

> SROIE's official Task 3 metric is F1 over the four fields. The numbers above use ReceiptFlow's own normalization, so they are **not directly comparable** with the ICDAR 2019 leaderboard.

---

## 5. System architecture

**Profile**: a modular monolith with a background worker, built with Hexagonal Architecture (Ports and Adapters). It has no microservices, no Redis and no message broker. PostgreSQL acts as the database, the job queue and the outbox.

```mermaid
flowchart LR
    subgraph Users
        SUB["Submitter"]
        REV["Reviewer"]
    end
    subgraph App["ReceiptFlow AI (one codebase)"]
        UI["Web UI"]
        API["FastAPI"]
        WRK["Background worker"]
        CLI["CLI benchmark / DataOps"]
        CORE["Application + Domain"]
        DB[("PostgreSQL or SQLite<br/>cases, jobs, outbox")]
        FS[("Receipt image storage")]
    end
    subgraph Cloud["Cloud AI APIs"]
        OCR["PaddleOCR-VL / Unlimited-OCR"]
        LLM["LLM / VLM (strict JSON schema)"]
    end
    subgraph Auto["Automation"]
        N8N["n8n"]
        GS["Google Sheets"]
    end
    SUB --> UI --> API --> CORE
    REV --> UI
    WRK --> CORE
    CLI --> CORE
    CORE --> DB
    CORE --> FS
    CORE --> OCR
    CORE --> LLM
    CORE -->|"signed webhook"| N8N
    N8N --> GS
    N8N -->|"signed callback"| API
```

**Layer rules** (enforced automatically by an AST test, `tests/unit/test_architecture_invariants.py`):

| Layer | Path | May import |
|---|---|---|
| Domain | `src/receiptflow/domain/` | Python standard library only |
| Ports | `src/receiptflow/ports/` | `domain` |
| Application | `src/receiptflow/application/` | `domain`, `ports` |
| Adapters | `src/receiptflow/adapters/` | `domain`, `ports`, infrastructure libraries |
| Composition root | `src/receiptflow/bootstrap.py` | Everything (the only place adapters are wired) |

The same test also fails the build on `print()`, on files over 300 lines, on generic file names (`utils.py`, `helpers.py`), and on module docstrings that describe more than one responsibility.

**Key design decisions** are recorded as ADRs in [`docs/decisions/`](./docs/decisions/):

| ADR | Decision |
|---|---|
| [0001](./docs/decisions/0001-hexagonal-modular-monolith.md) | Hexagonal modular monolith. No microservices or LangGraph yet. |
| [0002](./docs/decisions/0002-cloud-api-inference-and-spatial-prompting.md) | 100 % Cloud API inference (no local GPU), spatial `[Lxx]` prompting, strict JSON schema |
| [0003](./docs/decisions/0003-postgresql-queue-and-transactional-outbox.md) | PostgreSQL `SKIP LOCKED` job queue and transactional outbox to n8n |
| [0004](./docs/decisions/0004-dataset-governance-and-external-api-gate.md) | SROIE as primary benchmark, merchant-group splits, external-API license gate |

The full HLD/LLD is in [`docs/architecture/PROJECT_DESIGN.md`](./docs/architecture/PROJECT_DESIGN.md).

---

## 6. AI extraction pipelines

All pipelines implement the same port, `ExtractionPipelinePort`. You switch between them in configuration; no code changes.

| Code | Flow | Purpose |
|---|---|---|
| `A_paddle_vl_llm` | Cloud PaddleOCR-VL → spatial `[Lxx]` text → Cloud LLM (strict JSON) | Planned production candidate |
| `B_direct_vlm` | Receipt image → Cloud VLM (strict JSON) | Baseline: is a separate OCR step worth it? |
| `C_unlimited_ocr_llm` | Cloud Unlimited-OCR → `[Lxx]` → Cloud LLM | Comparison with a second Baidu OCR model |
| `D_oracle_ocr_llm` | SROIE ground-truth words + boxes → `[Lxx]` → Cloud LLM | **Ablation**: removes OCR error, so the remaining error comes from the LLM |

Comparing A with D shows how much error comes from OCR and how much from the LLM picking the wrong line.

### 6.1 Techniques applied, and where they came from

| Technique | Idea borrowed from | Where it lives |
|---|---|---|
| **Spatial line reconstruction `[L01]…[Lnn]`**: OCR boxes on the same row are merged left-to-right, with spacing proportional to gaps | Layout-aware prompting (LATIN-Prompt; Microsoft DocLLM) | `domain/spatial_layout.py` |
| **Evidence by line ID**: the LLM returns `total_cost_line_ids: ["L05"]` instead of copying text. The backend maps the ID back to a bounding box for the reviewer UI. | Reduces output tokens and enables grounding | `domain/value_objects.py::build_evidence_map` |
| **Strict JSON schema** (`response_format: json_schema, strict: true`, `temperature 0`) | Constrained decoding (XGrammar, SGLang) as exposed by Cloud providers | `adapters/outbound/ai_cloud/cloud_llm_vlm_adapters.py` |
| **Untrusted-input fencing**: OCR text sits inside `<untrusted_receipt_ocr>` tags and the prompt tells the model to ignore instructions found there | Prompt-injection defence | `prompts/extract_spatial_ocr_v1.txt` |
| **Disable unused branches** in PaddleOCR-VL (`useChartRecognition=false`, `useFormulaRecognition=false`) | Coarse-to-fine layout design of PaddleOCR-VL | `configs/pipelines.toml` |
| **Pixel budget**: images are resized to a 1600 px long side, aspect ratio kept, before upload | Vision-token cost scales with resolution (FastVLM, dynamic-resolution VLMs) | `adapters/outbound/storage/local_receipt_storage.py`, `max_pixels` in config |
| **Arithmetic cross-check**: `subtotal − discount + tax == total`; cash-tendered and change lines are excluded | Domain validation | `domain/verification.py` |

> These techniques are **implemented**. Whether each one actually improves accuracy or latency **has not been measured yet**. That needs the ablation runs in [Section 4.3](#43-not-run-yet-model-accuracy-latency-and-cost).

### 6.2 Monetary normalization (exact `Decimal`, never `float`)

| Input | Output | Rule |
|---|---|---|
| `60.30`, `RM 9.00`, `1,250.80` | `60.30`, `9.00`, `1250.80` (MYR) | Two-digit cents after `.` |
| `185.000đ`, `1,250,500 VND` | `185000`, `1250500` (VND) | Three-digit thousand groups |
| `320.500,00 VNĐ` | `320500` | Vietnamese thousands with zero cents |
| `185k`, `185 nghìn` | `185000` | Shorthand suffixes from `configs/normalization_rules.toml` |
| `185.00Ođ` | `185000` | OCR letter `O` next to a digit fixed to `0` |
| `[MỜ KHÔNG ĐỌC ĐƯỢC]` (unreadable) | `null` | Never guess a number |

---

## 7. Business workflow and data model

### 7.1 Case lifecycle

```mermaid
stateDiagram-v2
    [*] --> SUBMITTED: upload v1
    SUBMITTED --> EXTRACTING: worker claims job
    EXTRACTING --> READY_FOR_REVIEW: OCR + LLM succeeded
    EXTRACTING --> READY_FOR_REVIEW: retries exhausted (manual entry fallback)
    READY_FOR_REVIEW --> APPROVED: reviewer approves
    READY_FOR_REVIEW --> CHANGES_REQUESTED: reviewer asks for new photo
    CHANGES_REQUESTED --> SUBMITTED: submitter uploads v(n+1)
    APPROVED --> [*]
```

`processing_status` and `sync_status` (`NOT_APPLICABLE`, `PENDING_SYNC`, `SYNCED`, `SYNC_FAILED`) are **separate fields**. A case can stay `APPROVED` while the Google Sheets sync is `SYNC_FAILED`. The approval is never lost.

### 7.2 Entities (ubiquitous language)

| Entity | Table | Meaning |
|---|---|---|
| `ExpenseCase` | `expense_case` | One expense claim by one submitter |
| `SubmissionVersion` | `submission_version` | One uploaded image; `UNIQUE(expense_case_id, version_number)` |
| `ExtractionRun` | `extraction_run` | One AI run, with `pipeline_code`, model versions, `prompt_sha256`, `config_sha256`, latencies, cost, risk flags |
| `ReviewDecision` | `review_decision` | Reviewer's final values, the list of fields they edited, and any change-request message |
| `Job` | `job` | Background work item with lease (`locked_until`) and attempt counter |
| `OutboxEvent` | `outbox_event` | Event for n8n, written **in the same transaction** as the review; `UNIQUE(idempotency_key)` |
| `SyncRecord` | `sync_record` | Google Sheets sync result, upserted by `idempotency_key` |

Roles: `SUBMITTER` can only see and re-submit their own cases. Only `REVIEWER` can approve or request changes.

DDL: [`configs/sql/postgres_schema.sql`](./configs/sql/postgres_schema.sql) and [`configs/sql/sqlite_schema.sql`](./configs/sql/sqlite_schema.sql).

### 7.3 Edge cases handled

| Situation | Behaviour |
|---|---|
| Corrupt file or wrong format | Magic-byte check; `400` on upload |
| File too large | `400` (limit `max_upload_bytes`, 10 MB by default) |
| Same image uploaded again | SHA-256 match sets `DUPLICATE_IMAGE`; the reviewer sees a warning |
| Total not readable | Field stays `null`; flag `MISSING_TOTAL_COST` |
| Several candidate totals | Flag `AMBIGUOUS_AMOUNT`, plus the list of candidate amounts |
| Cloud API timeout, `429` or `5xx` | Bounded retry with jitter, honouring `Retry-After`; after `max_job_attempts` the case opens for manual entry |
| Worker crashes mid-job | The lease expires and another worker reclaims the job |
| n8n or Sheets down | Outbox retries with backoff; the case stays `APPROVED` |
| Sheets row written but callback lost | The retry calls n8n `appendOrUpdate` keyed by `expense_case_id`, so no duplicate row is created |

---

## 8. Repository layout

```text
auto-ocr/
├── configs/                      # all runtime parameters (no hard-coding in src/)
│   ├── app.toml                  # server, security, database, storage, worker, paths
│   ├── pipelines.toml            # pipelines A/B/C/D, endpoints, timeouts, pricing
│   ├── ops.toml                  # DataOps bounds, MLOps gate thresholds, SLO policy
│   ├── normalization_rules.toml  # currency aliases, total/subtotal/cash keywords
│   ├── environments/             # dev.toml, staging.toml, production.toml overlays
│   ├── sql/                      # PostgreSQL and SQLite DDL
│   └── n8n/                      # 2 importable n8n workflow JSON files
├── prompts/                      # LLM/VLM prompt templates and response texts
├── data/manifests/               # governed manifests (images are git-ignored)
├── docker/                       # docker-compose.{dev,staging,prod}.yml
├── docs/
│   ├── architecture/PROJECT_DESIGN.md
│   ├── decisions/                # ADR 0001–0004
│   ├── runbooks/                 # incident runbook (API outage, sync failure, key leak)
│   └── quality/CHANGE_REVIEW.md  # PR checklist
├── src/receiptflow/
│   ├── domain/                   # entities, state machine, normalization, metrics, Ops engines
│   ├── ports/                    # Protocol contracts (driving and driven)
│   ├── application/              # use cases: submit, extract, review, sync, benchmark
│   ├── adapters/
│   │   ├── inbound/              # FastAPI routers, background worker
│   │   ├── outbound/             # Postgres, SQLite, Cloud AI, storage, HF importer, n8n
│   │   └── security/             # bearer and HMAC auth, rate limiter
│   ├── config/                   # the one settings loader and Pydantic schemas
│   ├── bootstrap.py              # composition root
│   ├── operations.py             # DataOps / MLOps / benchmark workflows
│   └── cli.py                    # `receiptflow` command
├── tests/{unit,integration}/     # 34 tests, including the AST architecture guard
├── web/                          # reviewer and submitter UI (HTML/JS/CSS)
├── Dockerfile                    # multi-stage, non-root, uv-based
└── pyproject.toml / uv.lock      # dependencies, managed only with uv
```

---

## 9. Quick start (local, no Docker, no GPU)

**Requirements**: Windows, macOS or Linux; [`uv`](https://docs.astral.sh/uv/) ≥ 0.12; internet access. `uv` installs Python 3.12 automatically from `.python-version`.

```powershell
# 1. Install the exact locked dependencies
uv sync --locked

# 2. Create your local environment file (never commit it)
Copy-Item .env.example .env        # macOS/Linux: cp .env.example .env

# 3. Download ICDAR2019-SROIE from Hugging Face (all 987 receipts, about 500 MB of images)
uv run receiptflow import-sroie --train-limit 626 --test-limit 361 --output data/processed/sroie_full_987_manifest.jsonl

# 4. Verify data quality and the evaluation logic
uv run receiptflow dataops-audit --manifest data/processed/sroie_full_987_manifest.jsonl
uv run receiptflow mlops-gate

# 5. Run API + worker + web UI in one process (SQLite, dev mode)
uv run receiptflow serve --role unified --port 8000
```

Open <http://localhost:8000>. In `dev`, two demo tokens are built in. Use the dropdown in the UI to switch between them:

| Token | Role |
|---|---|
| `dev-submitter-token` | `SUBMITTER` |
| `dev-reviewer-token` | `REVIEWER` |

> Without API keys the upload flow works, but extraction fails after its retries and the case opens in **manual-entry mode**. This is the intended fallback.

---

## 10. Configuration and environments

Configuration is loaded **once** at startup, in this order (later wins):

1. `configs/*.toml` (base)
2. `configs/environments/<APP_ENV>.toml` (overlay)
3. Environment variables / `.env`

The result is validated by Pydantic. **The process refuses to start** on invalid or missing settings. For example, `staging` and `production` need `DATABASE_URL` and `N8N_WEBHOOK_SECRET`.

| | `dev` | `staging` | `production` |
|---|---|---|---|
| Database | SQLite | PostgreSQL 16 (pool 2–10) | PostgreSQL 16 (pool 4–20) |
| Rate limiting | off | 30 submits/min, 60 reviews/min | 20 submits/min, 50 reviews/min |
| n8n HMAC required | no | yes | yes |
| Demo tokens | yes | no | no |
| Log level | DEBUG | INFO | INFO |
| Worker | in-process (`unified`) | separate container | separate container, read-only filesystem |

**Environment variables**

| Variable | Required | Purpose |
|---|---|---|
| `APP_ENV` | | `dev` (default), `staging`, `production` |
| `SERVICE_ROLE` | | `unified`, `api`, `worker` |
| `HOST`, `PORT`, `LOG_LEVEL` | | Server overrides |
| `DB_BACKEND`, `DATABASE_URL` | staging/prod | `postgres` + `postgresql://user:pass@host:5432/db` |
| `API_AUTH_TOKENS_JSON` | staging/prod | `{"<token>": {"user_id": "...", "role": "SUBMITTER"\|"REVIEWER"}}` |
| `N8N_WEBHOOK_SECRET` | staging/prod | HMAC-SHA256 secret, shared with n8n |
| `N8N_APPROVED_SYNC_WEBHOOK_URL`, `N8N_CHANGE_REQUEST_WEBHOOK_URL` | | n8n webhook URLs |
| `ACTIVE_PIPELINE` | | Override `active_pipeline` (`A_paddle_vl_llm`, `B_direct_vlm`, `C_unlimited_ocr_llm`) |
| `PADDLE_OCR_VL_API_KEY`, `PADDLE_OCR_VL_ENDPOINT_URL` | Pipeline A | Cloud PaddleOCR-VL |
| `UNLIMITED_OCR_API_KEY`, `UNLIMITED_OCR_ENDPOINT_URL` | Pipeline C | Cloud Unlimited-OCR |
| `LLM_API_KEY`, `LLM_ENDPOINT_URL`, `LLM_MODEL` | A, C, D | OpenAI-compatible chat completions endpoint |
| `VLM_API_KEY`, `VLM_ENDPOINT_URL`, `VLM_MODEL` | B | OpenAI-compatible multimodal endpoint |

Every `ExtractionRun` stores `config_sha256` and `prompt_sha256`, so any result can be traced back to the exact configuration and prompt that produced it.

---

## 11. CLI reference

```text
receiptflow serve          [--role unified|api|worker] [--host H] [--port P]
receiptflow worker         [--once]
receiptflow import-sroie   [--train-limit N] [--test-limit N] [--output PATH]
receiptflow dataops-audit  [--manifest PATH]
receiptflow mlops-gate
receiptflow benchmark      --pipeline A_paddle_vl_llm|B_direct_vlm|C_unlimited_ocr_llm|D_oracle_ocr_llm
                           [--split dev|val|test|workflow] [--manifest PATH] [--unlock-final-test]
```

| Command | What it does |
|---|---|
| `serve` | Starts FastAPI. With `--role unified` it also runs the worker in a background thread. |
| `worker` | Runs only the job and outbox loop. `--once` processes a single batch and exits. |
| `import-sroie` | Downloads SROIE over HTTPS (no extra library), 12 threads in parallel, skipping files already on disk; writes the manifest and audits it. |
| `dataops-audit` | Checks manifest schema, unique IDs, SHA-256 format, split disjointness and license flags |
| `mlops-gate` | Runs the golden regression slice; exits non-zero on `BLOCK` |
| `benchmark` | Runs a pipeline over a split; prints JSON metrics. `test` is refused without `--unlock-final-test`. |

---

## 12. HTTP API reference

Interactive docs: <http://localhost:8000/docs> (OpenAPI generated by FastAPI).

All `/v1/cases` routes require `Authorization: Bearer <token>`. Every response carries `X-Request-ID` for tracing.

| Method & path | Role | Description | Success | Errors |
|---|---|---|---|---|
| `POST /v1/cases` (multipart: `file`, `purpose`, `description`) | SUBMITTER | Create a case and queue extraction | `202` | `400`, `401`, `429` |
| `GET /v1/cases?processing_status=&limit=` | any | List cases (a submitter sees only their own) | `200` | `401` |
| `GET /v1/cases/{id}` | owner or REVIEWER | Full snapshot: versions, runs, decisions, sync records | `200` | `403`, `404` |
| `GET /v1/cases/{id}/versions/{n}/image` | owner or REVIEWER | Stored receipt image | `200` | `403`, `404` |
| `POST /v1/cases/{id}/versions` (multipart: `file`) | owner | Upload version n+1 (only when `CHANGES_REQUESTED`) | `202` | `403`, `409` |
| `POST /v1/cases/{id}/reviews` (JSON) | REVIEWER | `APPROVE` or `REQUEST_CHANGES` | `200` | `400`, `403`, `409` |
| `POST /v1/webhooks/n8n/sync-callback` | n8n (HMAC) | Report the Sheets sync result | `200` | `401` |
| `GET /health`, `GET /ready` | none | Liveness and readiness | `200` | |
| `GET /metrics` | none | Prometheus text metrics | `200` | |
| `GET /ops/diagnostics` | none | SLO burn rates plus automated root-cause hint | `200` | |

Example review body:

```json
{
  "submission_version_id": "…",
  "decision_type": "APPROVE",
  "seller": "INDAH GIFT & HOME DECO",
  "timestamp": "2018-10-19",
  "total_cost": "60.30",
  "currency": "MYR"
}
```

Errors use a single format: `{"error_code": "FORBIDDEN", "detail": "…", "correlation_id": "…"}`.

---

## 13. n8n and Google Sheets integration

Two workflows are provided in [`configs/n8n/`](./configs/n8n/). In n8n choose **Workflows → Import from file**.

| File | Trigger | Steps |
|---|---|---|
| `workflow_1_change_request_notification.json` | `POST /webhook/receiptflow-request-changes` | Verify HMAC → format the message to the submitter → respond with `executionId` |
| `workflow_2_google_sheets_idempotent_sync.json` | `POST /webhook/receiptflow-sync` | Verify HMAC → Google Sheets **append or update, matched on `expense_case_id`** → sign the callback → `POST /v1/webhooks/n8n/sync-callback` |

**Set up**

1. Set these n8n environment variables: `N8N_WEBHOOK_SECRET` (the same value as the backend), `GOOGLE_SHEETS_DOCUMENT_ID`, and `RECEIPTFLOW_API_BASE_URL` (for example `http://api:8000`).
2. In n8n, create a Google Sheets credential and attach it to the Sheets node.
3. Create a sheet named `Expenses` with these header columns: `expense_case_id, case_code, approved_version, submitter_user_id, purpose, seller, seller_address, timestamp, total_cost, currency, idempotency_key, decided_at`.
4. Activate both workflows. If n8n runs on another host, point `N8N_*_WEBHOOK_URL` at it.

**Signature contract**: the request body is compact JSON with sorted keys (`separators=(",", ":")`, UTF-8, non-ASCII not escaped). The header is `X-ReceiptFlow-Signature: sha256=<hex HMAC of the exact body bytes>`. The `Idempotency-Key` header carries `sheets_sync:<expense_case_id>:v<version>`.

> The two workflow files have been checked for structure by a contract test. They **have not yet been run against a live n8n instance and a real Google Sheet**. Do one end-to-end check before your demo.

---

## 14. Docker deployment: dev, staging, production

```powershell
# dev: unified app + PostgreSQL 16 + n8n
docker compose -f docker/docker-compose.dev.yml up --build

# staging: separate api and worker containers, PostgreSQL, n8n; needs secrets in your shell or an env file
docker compose -f docker/docker-compose.staging.yml up -d --build

# production: read-only root filesystem, CPU and memory limits, separate api and worker
docker compose -f docker/docker-compose.prod.yml up -d
```

| Image property | Value |
|---|---|
| Base | `python:3.12-slim`, multi-stage |
| Dependency install | `uv sync --frozen --no-dev` (reproducible from `uv.lock`) |
| User | non-root `appuser` (uid 10001) |
| Healthcheck | `GET /health` (skipped for the `worker` role) |
| Excluded from the image | `.env*`, keys, tests, docs, raw data, local rulebooks |

Production compose files use `${VAR:?message}`, so a missing secret stops startup with a clear message.

> The Docker files were written and checked for syntax, but **have not been run on the development machine, because Docker is not installed there**. CI builds the image and runs the DataOps and MLOps gates inside it.

---

## 15. DataOps, MLOps and AIOps

| Area | Mechanism | Where |
|---|---|---|
| **DataOps** | Manifests carry provenance (`dataset_source`, `sha256`, `allow_external_api`, `allow_demo_display`); merchant-group splits; a locked test split; an external-API license gate | `domain/data_quality_auditor.py`, `receiptflow dataops-audit` |
| **MLOps** | Versioned prompts and configs (SHA-256 stored on each run); a golden regression slice; a promotion gate with thresholds from `configs/ops.toml`; bootstrap 95 % CI; Google ML Test Score readiness pillars | `domain/mlops_gate.py`, `receiptflow mlops-gate` |
| **AIOps / SRE** | Per-stage latency (`ocr_ms`, `llm_ms`, `total_ms`); multi-window, multi-burn-rate SLO alerts (Google SRE workbook); **drift signal = share of reviews where the human edited a field**; automated fault localization (OCR vs LLM vs Sheets sync) with runbook hints | `domain/telemetry_aggregator.py`, `domain/incident_diagnostician.py`, `/metrics`, `/ops/diagnostics` |
| **Resilience** | Timeouts per call; bounded retry with jitter; `Retry-After`; job leases; dead-letter queue; manual-entry fallback; transactional outbox | `adapters/outbound/ai_cloud/http_retry_client.py`, `application/process_extraction.py` |

MLOps promotion thresholds (`configs/ops.toml`):

| Metric | Threshold |
|---|---|
| Seller CER | ≤ 0.18 |
| Seller exact match | ≥ 0.80 |
| Timestamp exact match | ≥ 0.85 |
| Total-cost exact match | ≥ 0.90 |
| Document exact match | ≥ 0.75 |
| Failure ratio | ≤ 0.05 |
| Extraction P95 | ≤ 15 000 ms |

These are **design targets** chosen before any model run. Revisit them after the first real benchmark.

Incident handling: [`docs/runbooks/EXTERNAL_API_AND_SYNC_FAILURE.md`](./docs/runbooks/EXTERNAL_API_AND_SYNC_FAILURE.md).

---

## 16. Testing and quality gates

```powershell
uv lock --check
uv run ruff check .
uv run ruff format --check .
uv run mypy src                                   # strict mode
uv run receiptflow dataops-audit
uv run receiptflow mlops-gate
uv run pytest --cov=receiptflow --cov-fail-under=85
```

**Latest local result (2026-11-30, Python 3.12.13, Windows):**

| Gate | Result |
|---|---|
| Lockfile | pass (37 packages) |
| Ruff lint and format | pass |
| Mypy strict | pass (64 source files, 0 issues) |
| Pytest | **33 passed, 1 skipped** |
| Coverage | **85.65 %** (domain ≥ 84 %, ports 100 %, application ≥ 89 %) |

The skipped test is the PostgreSQL `SKIP LOCKED` contract test. It runs only when `TEST_POSTGRES_URL` is set, which CI does with a `postgres:16-alpine` service. It has **not run locally**.

| Test area | Files |
|---|---|
| Architecture guard (AST) | `tests/unit/test_architecture_invariants.py` |
| Domain, normalization, Ops engines | `tests/unit/test_domain_core_and_normalization.py`, `test_ops_and_evaluation_domain.py` |
| Use cases with in-memory fakes | `tests/unit/test_application_use_cases.py`, `test_failure_branches_and_rate_limit.py` |
| Config loading for 3 environments | `tests/unit/test_config_loader.py` |
| n8n contract and git hygiene | `tests/unit/test_n8n_workflows_and_git_hygiene.py` |
| SQLite, storage, Cloud AI (mocked HTTP), n8n signing | `tests/integration/*` |
| End-to-end HTTP: auth, ownership (IDOR), review, HMAC callback, metrics | `tests/integration/test_http_api_worker_and_ops.py` |
| SROIE importer and Pipeline D | `tests/integration/test_sroie_importer_and_oracle_ablation.py` |

Optional pre-commit hooks (block secrets and local rulebook files, run Ruff and Mypy):

```powershell
uvx pre-commit install
```

---

## 17. CI/CD

| Workflow | Trigger | Jobs |
|---|---|---|
| [`.github/workflows/ci.yml`](./.github/workflows/ci.yml) | push to `main`/`staging`/`develop`, PRs | uv sync → lock check → Ruff → Mypy → DataOps audit → MLOps gate → pytest with PostgreSQL service (coverage ≥ 80 %) → Docker build → gates inside the image |
| [`.github/workflows/cd-promote.yml`](./.github/workflows/cd-promote.yml) | push to `main`, manual | Quality gate → build and push an image tagged with the commit SHA to GHCR → **staging** environment check → **production** environment check |

The CD workflow promotes **one immutable image** from staging to production. It does not deploy to a real host: connect it to your platform (VM, Cloud Run, ECS, and so on) and add GitHub environment protection rules.

---

## 18. Security and data handling

- **Secrets** live only in `.env` or the platform's secret store. `.env`, `.env.*` (except `.env.example`), `*.pem`, `*.key` and `*credentials*.json` are git-ignored and excluded from Docker images.
- **Authentication**: static bearer tokens mapped to `user_id` and role (MVP). **Authorization** is checked on the server for every object: a submitter cannot read another person's case (`403`).
- **Webhooks**: HMAC-SHA256, compared in constant time (`hmac.compare_digest`).
- **Uploads**: magic-byte type check, size limit, EXIF orientation fix, re-encoding to JPEG, and path-traversal protection on storage keys.
- **LLM safety**: receipt text is treated as untrusted input; the output must match a strict schema and is validated again in the backend. LLM output is never executed.
- **Dataset license gate**: benchmark runs stop if any sample has `allow_external_api = false`.
- **Rate limiting** on submit and review endpoints in staging and production.

---

## 19. Known limitations and open items

| # | Item | Status |
|---|---|---|
| 1 | Model accuracy, latency and cost for pipelines A–D | **Not run**: needs API keys |
| 2 | Vietnamese accuracy | **Not measured**: needs licensed MC-OCR or consented Vietnamese samples |
| 3 | Cloud PaddleOCR-VL and Unlimited-OCR request and response format | Adapters follow the documented layout-parsing and OpenAI-compatible formats; **check against your actual provider** before benchmarking |
| 4 | `max_pixels` in Pipeline B's `image_url` | Not a standard OpenAI field; some providers may ignore or reject it |
| 5 | n8n workflows against live Google Sheets | Structure tested; **not run end-to-end** |
| 6 | Docker Compose stacks | Not run locally (Docker not installed); built in CI |
| 7 | PostgreSQL adapter | Contract test runs in CI only |
| 8 | Authentication | Static tokens; replace with OIDC/SSO for real users |
| 9 | Rate limiter | In-memory, per process; use a shared store if you run several API replicas |
| 10 | Receipt storage | Local disk volume; move to object storage for multi-host deployments |
| 11 | Near-duplicate detection | dHash is computed and stored, but only exact SHA-256 matches raise a warning today |

---

## 20. Roadmap

1. **Spike benchmark**: run pipelines A, B, D (and C if available) on `val`; fill in the table in Section 4.3; choose the demo pipeline from the data.
2. **Error analysis** by field and by image quality; measure the effect of each Section 6.1 technique (ablation).
3. **Vietnamese evaluation** with properly licensed MC-OCR data, reported in its own table.
4. **Live automation demo**: n8n + Google Sheets end to end, including a test where the network drops after the Sheets write.
5. **Final report**: one run on the locked `test` split; latency P50/P95 and cost per 100 receipts; a small user trial if possible (state the number of participants and the conditions).

---

## 21. References

**Dataset**

- Huang, Z. et al. (2019). *ICDAR2019 Competition on Scanned Receipt OCR and Information Extraction.* ICDAR 2019, pp. 1516–1520. Hugging Face mirror: `jsdnrs/ICDAR2019-SROIE` (CC BY 4.0).
- Vu, X.-S. et al. (2021). *MC-OCR Challenge: Mobile-Captured Image Document Recognition for Vietnamese Receipts.* RIVF 2021. (Planned; not included.)

**Methods that informed the design**

- Baidu PaddlePaddle Team. *PaddleOCR-VL* technical reports and documentation, <https://www.paddleocr.ai>.
- Wang, D. et al. (2024). *DocLLM: A Layout-Aware Generative Language Model for Multimodal Document Understanding.* ACL 2024.
- Wang, W. et al. (2023). *Layout and Task Aware Instruction Prompt for Zero-shot Document Image Question Answering* (LATIN-Prompt).
- Dong, Y. et al. (2024). *XGrammar: Flexible and Efficient Structured Generation Engine for Large Language Models.* arXiv:2411.15100.
- Zheng, L. et al. (2024). *SGLang: Efficient Execution of Structured Language Model Programs.* NeurIPS 2024.
- Vasu, P. K. A. et al. (2025). *FastVLM: Efficient Vision Encoding for Vision Language Models.* CVPR 2025.
- Breck, E. et al. (2017). *The ML Test Score: A Rubric for ML Production Readiness and Technical Debt Reduction.* IEEE Big Data 2017.
- Beyer, B. et al. (2018). *The Site Reliability Workbook*, chapter "Alerting on SLOs". O'Reilly / Google.

---

## 22. License and attribution

- **Source code**: no license file has been added yet. Choose one (for example MIT or Apache-2.0) before publishing.
- **ICDAR2019-SROIE data**: CC BY 4.0, as declared on the Hugging Face card. Credit the original authors (Section 3.1) whenever you redistribute data or publish results. Images are not stored in this repository.
- Model and API outputs are subject to your Cloud provider's terms.
