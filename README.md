# ReceiptFlow AI — Hệ thống Trích xuất Thông tin Biên lai & Tự động hóa Quy trình Chi tiêu

Dự án kết hợp **AI Extraction Pipeline** (trích xuất có cấu trúc 4 trường `seller`, `seller_address`, `timestamp`, `total_cost` kiểu `Decimal` chính xác từ ảnh biên lai bán lẻ, đối chứng 4 nhánh pipeline AI trên bộ chuẩn quốc tế **`jsdnrs/ICDAR2019-SROIE`** `CC-BY-4.0`, hỗ trợ song ngữ Anh/Malaysia `MYR` & Việt Nam `VND`) và **Human-in-the-Loop Workflow Automation** (duyệt chứng từ theo phiên bản, gửi yêu cầu bổ sung và đồng bộ chống trùng sang **Google Sheets** qua **n8n**).

> **Lưu ý học thuật về phạm vi dữ liệu:** `ICDAR2019-SROIE` (987 biên lai, `CC-BY-4.0`) là biên lai tiếng Anh tại Malaysia — kết quả benchmark trên SROIE phản ánh chất lượng xử lý biên lai trên bộ chuẩn này, không dùng để khẳng định thay cho tiếng Việt. Khi có quyền sử dụng hợp lệ bộ **MC-OCR** (hoặc mẫu tiếng Việt được phép sử dụng), hệ thống nạp manifest riêng và báo cáo độc lập.

---

## 1. Điểm nhấn Kiến trúc & Kỹ thuật

- **Strict Hexagonal Architecture (Ports & Adapters):**
  - `src/receiptflow/domain/`: Thuần Python stdlib (`0` thư viện ngoài), chứa toàn bộ thực thể nghiệp vụ (`ExpenseCase`, `SubmissionVersion`, `ExtractionRun`, `ReviewDecision`, `Job`, `OutboxEvent`, `SyncRecord`), state machine, chuẩn hóa tiền Việt và các động cơ `DataOps / MLOps / AIOps`.
  - `src/receiptflow/ports/`: Hợp đồng `Protocol` tách biệt rõ *Driving Ports* và *Driven Ports*.
  - `src/receiptflow/application/`: Điều phối các Use Cases và ranh giới giao dịch nguyên tử.
  - `src/receiptflow/adapters/`: Tách `inbound` (FastAPI, Background Worker) và `outbound` (PostgreSQL `FOR UPDATE SKIP LOCKED`, SQLite local fallback, Cloud `PaddleOCR-VL` / `Direct VLM` / `Unlimited-OCR`, Storage, n8n HMAC Webhook).
  - `src/receiptflow/bootstrap.py`: **Composition Root duy nhất** trong toàn bộ dự án.
  - Kiểm định tự động bằng **AST Test** (`tests/unit/test_architecture_invariants.py`): cưỡng chế chiều phụ thuộc Hexagonal, cấm `print()`, giới hạn `<= 300` dòng/file, và kiểm tra docstring đầu file 1 câu.
- **Tách biệt Tài nguyên 100% khỏi Code (`Resource Separation`):**
  - Toàn bộ tham số hệ thống, model, ngưỡng SLO, từ điển tiền tệ nằm trong `configs/*.toml`.
  - Hỗ trợ phân tầng 3 môi trường doanh nghiệp **`dev` / `staging` / `production`** qua `configs/environments/<APP_ENV>.toml` + biến môi trường `.env`.
  - Prompt nằm tại `prompts/` (tính mã băm `prompts_sha256` tự động lưu vào từng `extraction_run`); DDL SQL nằm tại `configs/sql/`.
- **Tối ưu Độ trễ & Độ chính xác từ Nghiên cứu BigTech (100% Cloud API):**
  - **Coarse-to-Fine Layout Pruning (*Baidu PaddleOCR-VL*):** Tắt các nhánh `useChartRecognition=false`, `useFormulaRecognition=false` không cần thiết cho biên lai bán lẻ và nén giữ tỉ lệ khung hình dài-hẹp trước khi truyền mạng.
  - **2D Spatial Verbalization `[Lxx]` (*Microsoft DocLLM / LATIN-Prompt*):** Gom các hộp OCR cùng dòng ngang thành cấu trúc `[L01]..[Lnn]` bọc trong thẻ `<untrusted_receipt_ocr>` chống prompt injection, ánh xạ ngược mã dòng sang tọa độ bounding box đối chiếu.
  - **Zero-Syntax-Error Constrained Decoding (*XGrammar / SGLang*):** Ép Strict JSON Schema phía Cloud LLM/VLM và kiểm chứng phương trình số học chéo (`subtotal - discount + tax == total_cost`).
- **DataOps, MLOps & AIOps tích hợp sẵn:**
  - `receiptflow dataops-audit`: Kiểm tra toàn vẹn manifest (MC-OCR / SROIE / CORD), chống rò rỉ nhóm cửa hàng giữa `dev/val/test`, và cổng bản quyền `allow_external_api`.
  - `receiptflow mlops-gate`: Chấm `CER`, Exact Match từng trường, khoảng tin cậy Bootstrap 95% CI và 4 trụ cột Google ML Test Score trước khi cho phép promote môi trường.
  - `/metrics` (Prometheus) & `/ops/diagnostics`: Giám sát SRE Multi-Window Multi-Burn-Rate SLO kết hợp phát hiện trôi dạt dữ liệu qua tỷ lệ người duyệt sửa trường (`Human Correction Rate`).

---

## 2. Cấu trúc Thư mục

```text
auto-ocr/
├── configs/
│   ├── app.toml, pipelines.toml, ops.toml, normalization_rules.toml
│   ├── environments/{dev.toml, staging.toml, production.toml}
│   ├── n8n/                        # 2 workflow JSON import trực tiếp vào n8n (Notification & Sheets Upsert)
│   └── sql/{postgres_schema.sql, sqlite_schema.sql}
├── prompts/                        # Template prompt tách rời khỏi src/
├── data/manifests/                 # Manifest dữ liệu có gắn cờ bản quyền & split
├── docker/                         # docker-compose.{dev,staging,prod}.yml
├── docs/{architecture,decisions,runbooks,quality}/
├── web/                            # Giao diện Submitter & Reviewer đối chiếu [Lxx]
├── src/receiptflow/
│   ├── domain/
│   ├── ports/
│   ├── application/
│   ├── adapters/{inbound,outbound,security}/
│   ├── config/
│   ├── bootstrap.py
│   ├── operations.py
│   └── cli.py
└── tests/{unit,integration}/
```

---

## 3. Cài đặt & Chạy nhanh bằng `uv` (Môi trường `dev` không cần GPU / Docker)

```powershell
# 1. Đồng bộ môi trường Python 3.12 khóa cứng qua uv.lock
uv sync --locked

# 2. Tạo file .env từ mẫu và điền Cloud API keys khi chạy trích xuất thật
Copy-Item .env.example .env

# 3. Kéo trọn bộ 987 biên lai thật từ Hugging Face (jsdnrs/ICDAR2019-SROIE: dev=488, val=138, test=361)
uv run receiptflow import-sroie --train-limit 626 --test-limit 361 --output data/processed/sroie_full_987_manifest.jsonl
uv run receiptflow dataops-audit --manifest data/processed/sroie_full_987_manifest.jsonl
uv run receiptflow mlops-gate

# 4. Chạy Benchmark các nhánh AI trên tập val (cần API key trong .env; nhánh D đo riêng lỗi LLM trên Oracle OCR)
uv run receiptflow benchmark --pipeline A_paddle_vl_llm --split val --manifest data/processed/sroie_full_987_manifest.jsonl
uv run receiptflow benchmark --pipeline B_direct_vlm --split val --manifest data/processed/sroie_full_987_manifest.jsonl
uv run receiptflow benchmark --pipeline C_unlimited_ocr_llm --split val --manifest data/processed/sroie_full_987_manifest.jsonl
uv run receiptflow benchmark --pipeline D_oracle_ocr_llm --split val --manifest data/processed/sroie_full_987_manifest.jsonl

# 5. Khởi động đồng thời Web UI + FastAPI + Worker nền (chế độ unified dev trên SQLite)
uv run receiptflow serve --role unified --port 8000
```
Mở trình duyệt tại `http://localhost:8000` để thao tác vai trò `SUBMITTER` và `REVIEWER`, hoặc xem chẩn đoán AIOps tại `http://localhost:8000/ops/diagnostics`.

---

## 4. Triển khai Đa môi trường với Docker (`dev` / `staging` / `production`)

```powershell
# Môi trường Dev (Unified App + PostgreSQL 16 + n8n)
docker compose -f docker/docker-compose.dev.yml up --build

# Môi trường Staging (Tách container API + Worker SKIP LOCKED + PostgreSQL 16 + n8n HMAC)
docker compose -f docker/docker-compose.staging.yml up -d --build

# Môi trường Production (Hardened read-only rootfs, giới hạn CPU/RAM, tách API & Worker)
docker compose -f docker/docker-compose.prod.yml up -d
```

---

## 5. Cổng Chất lượng Tự động (Quality Gates)

```powershell
uv lock --check
uv run ruff check .
uv run ruff format --check .
uv run mypy src
uv run receiptflow dataops-audit
uv run receiptflow mlops-gate
uv run pytest --cov=receiptflow --cov-fail-under=80
```
