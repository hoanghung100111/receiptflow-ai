# ReceiptFlow AI — Tài liệu Thiết kế Hệ thống & Kiến trúc Chi tiết (HLD & LLD)

- **Phiên bản:** `1.0.0`
- **Cập nhật:** `2026-11-30`
- **System Profile:** `P1 (MVP / Single Modular Monolith + Worker)` + `AX (AI/ML Overlay)`
- **Kiến trúc phần mềm:** `Hexagonal Architecture (Ports & Adapters)`
- **Trạng thái:** Bản thiết kế kiến trúc chốt trước khi viết code (`GATE 0–2`)

---

## 1. Bối cảnh, Phạm vi & Hiện trạng Môi trường (`GATE 0`)

### 1.1. Bài toán nghiệp vụ
Trong doanh nghiệp nhỏ, nhân viên phát sinh chi phí mua lẻ sẽ chụp ảnh biên lai gửi cho người phụ trách tổng hợp. Quy trình thủ công buộc người phụ trách phải đọc từng ảnh mờ/nhăn, gõ lại thông tin cửa hàng – ngày – số tiền, nhắn hỏi lại nếu ảnh thiếu thông tin, rồi nhập vào bảng Google Sheets.

**ReceiptFlow AI** giải quyết bài toán này bằng sự kết hợp giữa:
1. **AI Extraction Pipeline (Chiều sâu AI Engineer):** Trích xuất có cấu trúc 4 trường cốt lõi từ ảnh biên lai tiếng Việt, định lượng sai số (`CER`, Exact Match), độ trễ (P50/P95) và chi phí qua thực nghiệm đối chứng 3 kiến trúc AI.
2. **Human-in-the-Loop Workflow Automation (Bối cảnh AI Automation):** Quản lý hồ sơ chi tiêu có phiên bản (`submission_version`), hỗ trợ người duyệt kiểm chứng bằng chứng trực quan trên ảnh, tự động gửi thông báo yêu cầu bổ sung và đồng bộ chống trùng sang Google Sheets qua **n8n**.

### 1.2. Phạm vi chốt cho MVP (In Scope vs. Out of Scope)

| Hạng mục | Trong phạm vi MVP (In Scope) | Ngoài phạm vi MVP (Out of Scope) |
|---|---|---|
| **Loại chứng từ** | Ảnh biên lai bán lẻ (1 ảnh / lần nộp) — Benchmark chính trên **ICDAR2019-SROIE (`CC-BY-4.0`, tiếng Anh Malaysia `MYR`)**, hỗ trợ mở rộng song ngữ sang biên lai tiếng Việt (`VND` / MC-OCR) | Hóa đơn đỏ/e-invoice VAT nhiều trang PDF, kiểm định tính hợp lệ thuế/kế toán |
| **Trường dữ liệu AI** | `seller` (`company`), `seller_address` (`address`), `timestamp` (`date`), `total_cost` (`total`, kiểu `Decimal` chính xác) + `currency` | Bóc tách chi tiết từng dòng hàng hóa (line-items SKU) |
| **Trường người nộp** | `purpose` (Mục đích chi tiêu), `description` (Mô tả) | Quy trình tạm ứng / hoàn ứng đa cấp phòng ban |
| **Kiểm duyệt** | Người duyệt (`REVIEWER`) kiểm tra 100% trước khi đồng bộ | Tự động duyệt thẳng (auto-approve) không qua con người |
| **Tích hợp ngoài** | **n8n** điều phối thông báo bổ sung & ghi **Google Sheets** | Tích hợp trực tiếp ERP (SAP, MISA, Odoo) |
| **Pipelines AI đối chứng** | **A:** Cloud `PaddleOCR-VL` → LLM<br>**B:** Cloud `Direct VLM` → JSON<br>**C:** Cloud `Unlimited-OCR` → LLM<br>**D (Ablation):** `Oracle SROIE OCR Boxes` → `[Lxx]` → LLM | Tự huấn luyện (pre-train) lại VLM từ đầu |

### 1.3. Sự thật đã xác nhận vs. Giả định & Điều chưa biết

- **Sự thật đã xác nhận (Confirmed Facts từ khảo sát máy local):**
  - Hệ điều hành: Windows (`PowerShell`), đã cài sẵn `uv 0.12.3`.
  - Máy local **không có NVIDIA GPU rời**, chưa cài Docker local.
  - Định hướng hạ tầng đã chốt với chủ dự án:
    1. **100% AI Inference gọi qua Cloud API ngoài** (không phụ thuộc GPU local hay Colab).
    2. **Ưu tiên sử dụng bộ dữ liệu biên lai có sẵn** (MC-OCR, bổ sung SROIE/CORD cho kiểm thử đa bộ).
    3. **Database mục tiêu:** Thiết kế đầy đủ chuẩn **PostgreSQL** ngay từ đầu thông qua Repository Ports.
- **Giả định & Thông tin chờ xác minh khi chạy thực tế (`UNKNOWN` — không tự bịa số liệu theo `CORE-12`):**
  - Điều khoản giấy phép cụ thể của bản dữ liệu **MC-OCR** mà chủ dự án nắm giữ đối với việc gửi ảnh qua Cloud API bên thứ ba (`UNKNOWN` -> bắt buộc chặn bằng cờ `allow_external_api` trong manifest cho tới khi xác nhận).
  - Nhà cung cấp API cụ thể cho endpoint `PaddleOCR-VL` và `Unlimited-OCR` (ví dụ Baidu AI Studio / SiliconFlow / HuggingFace Dedicated Endpoint) cùng bảng giá token/request tại thời điểm chạy Spike.
  - Latency thực tế mạng Việt Nam tới các Cloud API và thông lượng của Google Sheets API qua n8n.

---

## 2. Yêu cầu, Bất biến (Invariants) & Tiêu chí Nghiệm thu (`GATE 1`)

### 2.1. Yêu cầu chức năng chính (Functional Requirements)
- **FR-01 (Nộp biên lai):** `SUBMITTER` tải lên 1 ảnh biên lai kèm `purpose` và `description`; hệ thống kiểm tra định dạng/kích thước/hash trùng, tạo `ExpenseCase` + `SubmissionVersion(v=1)` + `Job` xử lý nền.
- **FR-02 (Trích xuất AI & Đối chiếu):** Worker gọi pipeline AI đã cấu hình, trích xuất 4 trường theo schema chuẩn, ánh xạ mã dòng/tọa độ bằng chứng (`evidence_line_ids`), chuẩn hóa ngày/tiền và gắn cờ cảnh báo rủi ro.
- **FR-03 (Duyệt hoặc Yêu cầu bổ sung):** `REVIEWER` xem ảnh gốc cạnh dữ liệu AI, chỉnh sửa nếu cần, chọn `APPROVE` hoặc `REQUEST_CHANGES` (kèm nội dung nhắn gửi đã xác nhận).
- **FR-04 (Nộp bổ sung theo phiên bản):** Khi `SUBMITTER` nộp lại ảnh cho hồ sơ cần bổ sung, hệ thống tạo `SubmissionVersion(v=n+1)` thuộc cùng `expense_case_id`, giữ nguyên toàn bộ lịch sử phiên bản cũ.
- **FR-05 (Tự động hóa qua n8n):** Khi duyệt hoặc yêu cầu bổ sung, hệ thống phát `OutboxEvent` sang n8n để gửi thông báo hoặc ghi/cập nhật Google Sheets và nhận trạng thái phản hồi về `SyncRecord`.
- **FR-06 (Benchmark CLI):** Chạy đánh giá độc lập 3 pipeline (A, B, C) trên tập dữ liệu có nhãn, xuất báo cáo `CER`, Exact Match từng trường, tỷ lệ lỗi schema, P50/P95 latency và chi phí ước tính.

### 2.2. Mục tiêu Phi chức năng (Design Targets — Sẽ đo kiểm thực tế, không phải số đã đo)
- **Độ trễ phản hồi API nộp ảnh (Perceived Latency):** `POST /v1/cases` trả `202 Accepted` với mục tiêu thiết kế `P95 < 300ms` (trên mạng nội bộ, không tính thời gian chạy AI nền).
- **Độ trễ xử lý AI nền (End-to-End Extraction Latency):** Mục tiêu thiết kế `P50 < 6s`, `P95 < 15s` qua Cloud API; đo tách bạch `preprocess_ms`, `ocr_api_ms`, `llm_api_ms`, `validation_ms`.
- **Độ tin cậy đồng bộ:** `0` bản ghi bị nuốt mất sự kiện sau khi `COMMIT` quyết định duyệt; `0` dòng ghi trùng trên Google Sheets khi retry do mất mạng.

### 2.3. Tám Bất biến Nghiệp vụ & Dữ liệu (Explicit Invariants — `CORE-04`, `DAT-10`)

1. **`INV-01` (Tính bất biến lịch sử phiên bản):** Một `SubmissionVersion` và `ExtractionRun` sau khi hoàn tất không bị ghi đè khi người dùng nộp ảnh mới; lần nộp lại bắt buộc tăng `version_number = prev + 1` trên cùng `expense_case_id`, được bảo vệ bởi `UNIQUE (expense_case_id, version_number)`.
2. **`INV-02` (Giao dịch nguyên tử Duyệt + Outbox):** Việc lưu `ReviewDecision`, cập nhật trạng thái `ExpenseCase` và chèn `OutboxEvent` **bắt buộc nằm trong cùng 1 database transaction**. Không bao giờ gọi trực tiếp HTTP sang n8n bên trong transaction DB đang mở khóa.
3. **`INV-03` (Tách biệt Trạng thái Xử lý và Trạng thái Đồng bộ):** `processing_status` (`SUBMITTED`, `EXTRACTING`, `READY_FOR_REVIEW`, `CHANGES_REQUESTED`, `APPROVED`, `EXTRACTION_FAILED`) hoàn toàn độc lập với `sync_status` (`NOT_APPLICABLE`, `PENDING_SYNC`, `SYNCED`, `SYNC_FAILED`). Google Sheets lỗi không làm mất trạng thái `APPROVED`.
4. **`INV-04` (Khóa đồng bộ chống trùng):** Mỗi `ExpenseCase` chỉ có tối đa một phiên bản được duyệt cuối cùng đồng bộ thành 1 dòng duy nhất trên Google Sheets, đối soát qua khóa bất biến `expense_case_id` và `idempotency_key`.
5. **`INV-05` (Không bịa số tiền — trung thực khi thiếu/mờ):** Nếu trường không xuất hiện hoặc không đọc được, giá trị bắt buộc là `null` kèm cờ cảnh báo cho `REVIEWER`. Hệ thống tuyệt đối không tự nội suy `total_cost` nếu không có chuỗi gốc đối chứng.
6. **`INV-06` (Phân quyền cấp đối tượng — `SEC-02`):** `SUBMITTER` chỉ được xem và nộp bổ sung cho `ExpenseCase` có `submitter_user_id == current_user.id`. Chỉ `REVIEWER` mới có quyền gọi hành động tạo `ReviewDecision`.
7. **`INV-07` (Cổng kiểm soát bản quyền API ngoài — `AI-01`, `AI-06`):** Mọi ảnh từ bộ dữ liệu nghiên cứu (như MC-OCR) đi qua CLI/Worker phải có cờ `allow_external_api == True` trong manifest trước khi Adapter gửi byte ảnh/văn bản tới Cloud API bên thứ ba.
8. **`INV-08` (Chống rò rỉ dữ liệu đánh giá — `AI-01`):** Các ảnh thuộc tập `test` chỉ được mở khóa khi có cờ tường minh `--unlock-final-test` và không bao giờ được dùng làm few-shot example trong `prompts/`.

---

## 3. Lựa chọn Kiến trúc & Đối chiếu Rulebook (`GATE 2`)

### 3.1. Các phương án kiến trúc đã cân nhắc

| Phương án | Ưu điểm | Nhược điểm / Chi phí | Khả năng đảo ngược | Quyết định |
|---|---|---|---|---|
| **Option 1 (Chọn): Hexagonal Modular Monolith + PostgreSQL Queue (`SKIP LOCKED`) + Outbox sang n8n** | Ít thành phần hạ tầng nhất (1 DB duy nhất lo cả dữ liệu, hàng đợi job, và transactional outbox); cô lập tuyệt đối Domain với Cloud APIs; dễ chạy test unit 100% in-memory. | Bảng `job` trong Postgres không chịu tải hàng chục nghìn job/giây như broker chuyên dụng (nhưng quá dư cho quy mô doanh nghiệp nhỏ `P1`). | Rất cao: Nhờ `JobQueuePort`, nếu tải vượt ngưỡng có thể viết `RedisJobQueueAdapter` mà không sửa Use Case. | **CHỌN** (`CORE-02`, `ARC-01`) |
| **Option 2: Tách Microservices + Redis/Celery + LangGraph** | Tách tiến trình rõ ở quy mô lớn, hỗ trợ đồ thị agent nhiều vòng lặp. | Quá nặng vận hành cho 1 người; luồng trích xuất biên lai là tuyến tính rõ ràng, thêm Redis + LangGraph gây phức tạp debug vô ích (*resume-driven*). | Thấp, tốn công duy trì nhiều container/schema. | **LOẠI** (Xem `ADR-0001`, `ADR-0003`) |

### 3.2. Bảng đối chiếu kích hoạt quy tắc (`SYSTEM_DESIGN_RULEBOOK.md`)

| Nhóm Rule ID | Trạng thái | Lý do kích hoạt / Giải trình `N/A` |
|---|---|---|
| `CORE-01..12` | **ACTIVE** | Áp dụng toàn bộ 12 nguyên tắc nền tảng cho thiết kế, bất biến, ranh giới, lỗi rõ ràng và bằng chứng kiểm thử. |
| `FND-01, FND-02` | **ACTIVE** | Đo độ trễ phân rã từng chặng (API, OCR Cloud, LLM Cloud, DB, n8n) và báo cáo P50/P95. |
| `FND-03` | **ACTIVE (Nhẹ)** | Ước lượng dung lượng ảnh & chi phí token/100 biên lai kèm giả định rõ ràng. |
| `SCL-01..05` | **N/A (Phần lớn)** | Chưa cần Load Balancer đa node (`SCL-02`), Redis Cache (`SCL-04`) hay CDN (`SCL-05`) cho MVP `P1`. Giữ `SCL-03` (Stateless API/Worker, file lưu qua `ReceiptStoragePort`) để dễ đóng gói Docker. |
| `DAT-01, 02, 07, 10, 11` | **ACTIVE** | Dùng PostgreSQL (`DAT-01`), đánh index theo truy vấn hàng đợi/hồ sơ (`DAT-02`), UUIDv7/Business Code an toàn (`DAT-07`), khóa giao dịch & `SKIP LOCKED` (`DAT-10`), kiểm tra magic-bytes/kích thước file ảnh (`DAT-11`). |
| `DAT-04, 05, 06, 08, 09` | **N/A** | Chưa cần DB Replication, Sharding, Consistent Hashing hay Consensus đa node ở quy mô `P1`. |
| `COM-01, COM-02, COM-03` | **ACTIVE** | REST API có hợp đồng lỗi rõ (`COM-01`), hàng đợi `job` at-least-once với consumer idempotent (`COM-02`), Transactional Outbox phát sự kiện sang n8n (`COM-03`). |
| `COM-04` | **N/A (MVP)** | Trạng thái xử lý biên lai trên UI dùng polling đơn giản, chưa cần WebSocket phức tạp. |
| `REL-02, REL-03, REL-04` | **ACTIVE** | Giới hạn tốc độ gọi API đắt tiền (`REL-02`), timeout + bounded retry có jitter cho Cloud AI & n8n (`REL-03`), structured JSON logs kèm `correlation_id` không lộ secret (`REL-04`). |
| `ARC-01, ARC-03` | **ACTIVE** | Modular Monolith (`ARC-01`); phối hợp trạng thái không chung DB với Google Sheets qua Outbox + Đối soát idempotent (`ARC-03`). |
| `SEC-01, SEC-02, SEC-03` | **ACTIVE** | Xác thực người dùng & webhook signature từ n8n (`SEC-01`), kiểm tra quyền cấp bản ghi `SUBMITTER`/`REVIEWER` (`SEC-02`), quản lý API keys qua `.env` (`SEC-03`). |
| `SHP-01, SHP-02, SYS-01` | **ACTIVE** | Test bất biến/quyền/lỗi bằng `pytest`, kiểm tra tự động `ruff` + `mypy` (`SHP-01..02`), đồng bộ HLD & LLD (`SYS-01`). |
| `AI-01..06, AI-12..16` | **ACTIVE** | Quản lý provenance & split dữ liệu (`AI-01`), tách inference qua Port (`AI-02`), đánh giá có baseline `CER`/Exact Match (`AI-03..05`), cổng bản quyền/PII (`AI-06`), coi văn bản OCR là untrusted input chống prompt injection & giới hạn ngân sách (`AI-12..16`). |
| `AI-07..11, AI-18` | **N/A** | Hệ thống trích xuất biên lai trực tiếp, không dùng Vector DB RAG hay Agent Memory dài hạn. |

---

## 4. Thiết kế Mức cao — High-Level Design (HLD)

### 4.1. Sơ đồ Ngữ cảnh & Ranh giới Tin cậy (Trust Boundaries)

```mermaid
flowchart LR
    subgraph ClientZone["Vùng Người dùng (Untrusted Input)"]
        Sub["Người nộp (SUBMITTER)"]
        Rev["Người duyệt (REVIEWER)"]
    end

    subgraph AppZone["Vùng Ứng dụng ReceiptFlow AI (Hexagonal Monolith)"]
        UI["Web UI"]
        API["Inbound Adapter: FastAPI"]
        WRK["Inbound Adapter: Python Worker"]
        CLI["Inbound Adapter: Benchmark CLI"]
        CORE["Application & Domain Core (Use Cases + Ports + Invariants)"]
        DB[("PostgreSQL (Cases, Jobs, Outbox)")]
        FS[("Receipt File Storage")]
    end

    subgraph ExternalAI["Vùng Cloud AI APIs (External Network)"]
        OCR["Cloud OCR APIs (PaddleOCR-VL / Unlimited-OCR)"]
        LLM["Cloud VLM / LLM APIs (Strict JSON Schema)"]
    end

    subgraph AutomationZone["Vùng Automation & Đích (External)"]
        N8N["n8n Workflows (Webhook + Callback)"]
        GS["Google Sheets"]
        NTF["Kênh Thông báo (Email / Chat)"]
    end

    Sub --> UI
    Rev --> UI
    UI -->|"HTTPS + Auth Token"| API
    API --> CORE
    WRK --> CORE
    CLI --> CORE
    CORE --> DB
    CORE --> FS
    CORE -->|"HTTPS + Timeout/Retry"| OCR
    CORE -->|"HTTPS + Strict Schema"| LLM
    CORE -->|"Signed Webhook (Outbox)"| N8N
    N8N -->|"Signed Callback"| API
    N8N --> GS
    N8N --> NTF
```

### 4.2. Sequence Diagram — Luồng Nộp ảnh, Trích xuất AI & Duyệt đồng bộ

```mermaid
sequenceDiagram
    autonumber
    actor Sub as SUBMITTER
    participant API as FastAPI
    participant DB as PostgreSQL
    participant Wrk as Python Worker
    participant AI as Cloud OCR & LLM APIs
    actor Rev as REVIEWER
    participant N8N as n8n Workflow
    participant GS as Google Sheets

    Sub->>API: POST /v1/cases (image, purpose, description)
    API->>API: Validate magic bytes, size, SHA-256 / pHash
    API->>DB: BEGIN: Insert ExpenseCase + SubmissionVersion(v1) + Job(EXTRACT) -> COMMIT
    API-->>Sub: 202 Accepted (expense_case_id, status=SUBMITTED)

    loop Poll Queue (SELECT FOR UPDATE SKIP LOCKED)
        Wrk->>DB: Claim Job(EXTRACT) with lease_until
        Wrk->>AI: 1. Call Cloud OCR (ROI crop, timeout=15s)
        AI-->>Wrk: OCR boxes + lines
        Wrk->>Wrk: Build [Lxx] Spatial Prompt + untrusted tags
        Wrk->>AI: 2. Call Cloud LLM (Strict JSON Schema, timeout=10s)
        AI-->>Wrk: Structured JSON + evidence_line_ids
        Wrk->>Wrk: Domain Normalize + Arithmetic/Ambiguity Validation
        Wrk->>DB: BEGIN: Save ExtractionRun + Case(READY_FOR_REVIEW) + Job(DONE) -> COMMIT
    end

    Rev->>API: GET /v1/cases/{id}
    API-->>Rev: Image URL + Extracted Fields + Highlighted [Lxx] BBoxes + Risk Flags
    Rev->>API: POST /v1/cases/{id}/reviews (decision=APPROVE, edited_fields)
    API->>DB: BEGIN: Save ReviewDecision + Case(APPROVED, PENDING_SYNC) + OutboxEvent -> COMMIT
    API-->>Rev: 200 OK

    Wrk->>DB: Claim OutboxEvent(CASE_APPROVED)
    Wrk->>N8N: POST Webhook (expense_case_id, version, idempotency_key, payload)
    N8N->>GS: Lookup expense_case_id -> Upsert single row
    N8N->>API: POST /v1/webhooks/n8n/sync-callback (HMAC signed, SYNCED, sheet_row_ref)
    API->>DB: Update SyncRecord(SYNCED) + ExpenseCase(sync_status=SYNCED)
```

---

## 5. Thiết kế Chi tiết — Low-Level Design (LLD)

### 5.1. Cấu trúc Thư mục Chuẩn Hexagonal (`CLEAN_CODE_RULEBOOK` Mục XVI)

```text
auto-ocr/
├── pyproject.toml                       # Quản lý duy nhất qua uv (ruff, mypy, pytest)
├── uv.lock                              # Khóa phiên bản tái lập
├── .python-version                      # Ghim Python 3.12
├── .env.example                         # Mẫu biến môi trường (không chứa secret thật)
├── .gitignore
├── README.md
├── AGENTS.md
├── CLAUDE.md
├── CLEAN_CODE_RULEBOOK.md
├── SYSTEM_DESIGN_RULEBOOK.md
├── configs/                             # Tài nguyên cấu hình ngoài src/
│   ├── app.yaml                         # Timeout, retry, giới hạn kích thước ảnh, lease time
│   ├── pipelines.yaml                   # Khai báo Pipeline A, B, C (tên model, max_pixels, nhiệt độ=0)
│   └── evaluation.yaml                  # Cấu hình tập dữ liệu, quy tắc đánh giá, seed cố định
├── prompts/                             # Tài nguyên prompt ngoài src/ (quản lý SHA-256)
│   ├── extract_from_spatial_ocr_v1.txt  # Prompt cho Pipeline A & C (kèm thẻ cách ly dữ liệu OCR)
│   └── extract_direct_vlm_v1.txt        # Prompt cho Pipeline B (VLM đọc trực tiếp)
├── data/                                # Tài nguyên dữ liệu (gitignored file ảnh, chỉ lưu schema mẫu)
│   └── manifests/                       # JSONL manifest chứa provenance, split, cờ allow_external_api
├── migrations/                          # Phiên bản hóa schema PostgreSQL
├── docs/
│   ├── architecture/
│   │   └── PROJECT_DESIGN.md
│   ├── decisions/                       # ADRs (0001..0004)
│   ├── runbooks/
│   │   └── EXTERNAL_API_AND_SYNC_FAILURE.md
│   └── quality/
│       └── CHANGE_REVIEW.md
├── src/
│   └── receiptflow/
│       ├── __init__.py
│       ├── domain/                      # Thuần Python stdlib — KHÔNG import thư viện hạ tầng
│       │   ├── enums.py                 # CaseProcessingStatus, SyncStatus, DecisionType, RiskFlag...
│       │   ├── exceptions.py            # ReceiptFlowError và các ngoại lệ nghiệp vụ con
│       │   ├── value_objects.py         # MoneyVnd, ExtractedField, BoundingBox, ImageFingerprint...
│       │   ├── entities.py              # ExpenseCase, SubmissionVersion, ExtractionRun, ReviewDecision...
│       │   ├── normalization.py         # Module nhạy cảm: Chuẩn hóa tiền Việt, ngày giờ, tên cửa hàng
│       │   ├── verification.py          # Module nhạy cảm: Đối chiếu số học, phát hiện nhiều số tiền
│       │   ├── spatial_layout.py        # Thuật toán gom dòng [Lxx] từ tọa độ bounding box OCR
│       │   └── evaluation_metrics.py    # Module nhạy cảm: Tính CER và Exact Match theo chuẩn
│       ├── ports/                       # Hợp đồng trừu tượng (Protocol / ABC)
│       │   ├── repositories.py          # ExpenseCaseRepositoryPort, JobQueuePort, OutboxPort, UoWPort
│       │   ├── storage.py               # ReceiptStoragePort, DatasetLoaderPort
│       │   ├── ai_extraction.py         # OcrEnginePort, StructuredExtractorPort, ExtractionPipelinePort
│       │   └── automation.py            # AutomationWebhookPort
│       ├── application/                 # Use Cases điều phối luồng & ranh giới giao dịch
│       │   ├── submit_receipt.py        # Nhận ảnh lần đầu & nộp bổ sung phiên bản mới
│       │   ├── process_extraction.py    # Điều phối chạy AI pipeline, chuẩn hóa, lưu ExtractionRun
│       │   ├── review_receipt.py        # Ghi ReviewDecision + OutboxEvent trong 1 transaction
│       │   ├── dispatch_outbox.py       # Đẩy sự kiện sang n8n và xử lý callback đồng bộ
│       │   └── run_benchmark.py         # Chạy đánh giá đối chứng Pipeline A/B/C trên tập nhãn
│       ├── adapters/
│       │   ├── inbound/
│       │   │   ├── http_api/            # FastAPI routers, schemas request/response, authZ dependencies
│       │   │   ├── worker/              # Vòng lặp quét JobQueuePort và OutboxPort
│       │   │   └── cli_commands/        # Các lệnh benchmark, quản trị dataset
│       │   └── outbound/
│       │       ├── postgres/            # Triển khai SQL chuẩn PostgreSQL (SKIP LOCKED, Outbox)
│       │       ├── memory/              # In-Memory Fake Adapters phục vụ TDD nhanh & deterministic
│       │       ├── storage/             # Lưu trữ ảnh biên lai cục bộ / object storage + kiểm tra tệp
│       │       ├── ai_cloud/            # Cloud PaddleOCR-VL, Unlimited-OCR, Cloud VLM & LLM Adapters
│       │       └── n8n/                 # HTTP Webhook Client có ký HMAC & timeout/retry
│       ├── config/
│       │   └── settings.py              # Loader duy nhất đọc configs/*.yaml + .env (validate lúc chạy)
│       ├── bootstrap.py                 # Composition Root DUY NHẤT nối Adapters vào Application
│       └── cli.py                       # Entry point mỏng parse tham số dòng lệnh
└── tests/
    ├── unit/                            # Test Domain & Use Cases với In-Memory Adapters (>= 90% cov)
    ├── integration/                     # Test PostgreSQL queries, File storage, HTTP mock servers
    └── contract/                        # Kiểm tra schema JSON trả về từ AI APIs & webhook n8n
```

### 5.2. Hợp đồng các Cổng Trừu tượng (`src/receiptflow/ports/`)

Thiết kế theo **Interface Segregation** (nhỏ, gắn đúng nhu cầu bên gọi):

```python
# Bản đặc tả thiết kế chữ ký Port (chưa tạo file .py khi chưa bước sang pha code)


class OcrEnginePort(Protocol):
    """Đọc ảnh biên lai qua Cloud OCR API và trả về danh sách dòng/hộp văn bản."""

    async def recognize_receipt(self, image_bytes: bytes, mime_type: str) -> OcrDocumentResult: ...


class StructuredExtractorPort(Protocol):
    """Trích xuất 4 trường chuẩn từ văn bản OCR đã bố cục hóa [Lxx]."""

    async def extract_fields_from_layout_text(
        self, spatial_ocr_text: str, prompt_template: str
    ) -> RawExtractionPayload: ...


class ExtractionPipelinePort(Protocol):
    """Giao diện chung cho cả 3 phương án A (Paddle+LLM), B (Direct VLM), C (Unlimited+LLM)."""

    @property
    def pipeline_code(self) -> str: ...

    async def extract(self, image_bytes: bytes, mime_type: str) -> PipelineExecutionOutput: ...


class ExpenseCaseRepositoryPort(Protocol):
    """Lưu trữ và truy vấn hồ sơ chi tiêu cùng các phiên bản nộp."""

    async def get_by_id(self, case_id: UUID) -> ExpenseCase | None: ...
    async def find_by_image_sha256(self, sha256_hex: str) -> SubmissionVersion | None: ...
    async def save_new_case(self, case: ExpenseCase, version: SubmissionVersion) -> None: ...
    async def add_submission_version(self, version: SubmissionVersion) -> None: ...
    async def save_extraction_run(self, run: ExtractionRun, updated_case: ExpenseCase) -> None: ...
    async def save_review_decision(
        self, decision: ReviewDecision, updated_case: ExpenseCase
    ) -> None: ...


class JobQueuePort(Protocol):
    """Hàng đợi công việc nền hỗ trợ claim nguyên tử và thu hồi job treo."""

    async def enqueue(self, job: Job) -> None: ...
    async def claim_next_available(self, worker_id: str, lease_seconds: int) -> Job | None: ...
    async def mark_completed(self, job_id: UUID) -> None: ...
    async def mark_failed_or_retry(
        self, job_id: UUID, error_code: str, error_detail: str
    ) -> None: ...


class OutboxRepositoryPort(Protocol):
    """Lưu và lấy sự kiện gửi sang n8n theo mẫu Transactional Outbox."""

    async def append(self, event: OutboxEvent) -> None: ...
    async def claim_pending_batch(
        self, limit: int, lease_seconds: int
    ) -> Sequence[OutboxEvent]: ...
    async def mark_dispatched(self, event_id: UUID) -> None: ...
    async def record_sync_outcome(self, record: SyncRecord) -> None: ...


class UnitOfWorkPort(Protocol):
    """Quản lý ranh giới giao dịch nguyên tử giữa các Repository."""

    cases: ExpenseCaseRepositoryPort
    jobs: JobQueuePort
    outbox: OutboxRepositoryPort

    async def __aenter__(self) -> Self: ...
    async def __aexit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None: ...
    async def commit(self) -> None: ...
    async def rollback(self) -> None: ...
```

### 5.3. Thiết kế Cơ sở dữ liệu PostgreSQL (DDL Khái niệm & Ràng buộc)

Mọi bảng đều có khóa chính, khóa ngoại, `CHECK` trạng thái và `UNIQUE` bảo vệ bất biến ở tầng DB:

1. **`expense_case`**
   - `id UUID PRIMARY KEY`
   - `case_code VARCHAR(32) UNIQUE NOT NULL` (VD: `EXP-20261130-0001`)
   - `submitter_user_id UUID NOT NULL`
   - `purpose VARCHAR(255) NOT NULL`
   - `description TEXT`
   - `current_version_number INT NOT NULL DEFAULT 1 CHECK (current_version_number >= 1)`
   - `processing_status VARCHAR(32) NOT NULL` (`SUBMITTED`, `EXTRACTING`, `READY_FOR_REVIEW`, `CHANGES_REQUESTED`, `APPROVED`, `EXTRACTION_FAILED`)
   - `sync_status VARCHAR(32) NOT NULL DEFAULT 'NOT_APPLICABLE'` (`NOT_APPLICABLE`, `PENDING_SYNC`, `SYNCED`, `SYNC_FAILED`)
   - `created_at TIMESTAMPTZ NOT NULL`, `updated_at TIMESTAMPTZ NOT NULL`
   - *Index:* `(submitter_user_id, created_at DESC)`, `(processing_status, created_at ASC)`

2. **`submission_version`**
   - `id UUID PRIMARY KEY`
   - `expense_case_id UUID NOT NULL REFERENCES expense_case(id)`
   - `version_number INT NOT NULL CHECK (version_number >= 1)`
   - `storage_key TEXT NOT NULL`, `mime_type VARCHAR(64) NOT NULL`, `file_size_bytes INT NOT NULL`
   - `image_sha256 CHAR(64) NOT NULL`, `image_phash VARCHAR(32)`
   - `blur_score DOUBLE PRECISION`, `is_duplicate_warning BOOLEAN NOT NULL DEFAULT FALSE`
   - `submitted_at TIMESTAMPTZ NOT NULL`
   - *Constraint:* `UNIQUE (expense_case_id, version_number)` — bảo vệ `INV-01`.
   - *Index:* `(image_sha256)` — kiểm tra ảnh trùng tức thời.

3. **`extraction_run`**
   - `id UUID PRIMARY KEY`
   - `submission_version_id UUID NOT NULL REFERENCES submission_version(id)`
   - `pipeline_code VARCHAR(32) NOT NULL`, `ocr_provider_model VARCHAR(128)`, `llm_provider_model VARCHAR(128)`
   - `prompt_sha256 CHAR(64) NOT NULL`, `config_hash CHAR(64) NOT NULL`
   - `raw_ocr_payload JSONB`, `spatial_text TEXT`
   - `seller_raw TEXT`, `seller_normalized TEXT`
   - `seller_address_raw TEXT`, `seller_address_normalized TEXT`
   - `timestamp_raw TEXT`, `timestamp_normalized TIMESTAMPTZ`
   - `total_cost_raw TEXT`, `total_cost_normalized BIGINT CHECK (total_cost_normalized IS NULL OR total_cost_normalized >= 0)`
   - `currency VARCHAR(8)`
   - `evidence_map JSONB NOT NULL DEFAULT '{}'::jsonb` (ánh xạ trường -> mã dòng `[Lxx]` & tọa độ box)
   - `risk_flags JSONB NOT NULL DEFAULT '[]'::jsonb` (`MISSING_TOTAL`, `AMBIGUOUS_AMOUNT`, `LOW_IMAGE_CLARITY`, `DUPLICATE_IMAGE`...)
   - `ocr_latency_ms INT`, `llm_latency_ms INT`, `total_latency_ms INT`, `estimated_cost_usd NUMERIC(10, 6)`
   - `run_status VARCHAR(24) NOT NULL` (`SUCCEEDED`, `FAILED`), `error_code VARCHAR(64)`
   - `created_at TIMESTAMPTZ NOT NULL`

4. **`review_decision`**
   - `id UUID PRIMARY KEY`
   - `submission_version_id UUID NOT NULL UNIQUE REFERENCES submission_version(id)`
   - `reviewer_user_id UUID NOT NULL`
   - `decision_type VARCHAR(24) NOT NULL` (`APPROVE`, `REQUEST_CHANGES`)
   - `final_seller TEXT`, `final_seller_address TEXT`, `final_timestamp TIMESTAMPTZ`, `final_total_cost BIGINT`, `final_currency VARCHAR(8)`
   - `edited_fields JSONB NOT NULL DEFAULT '[]'::jsonb` (phục vụ đo `Human Correction Rate` cho AIOps/DataOps)
   - `change_request_message TEXT` (bắt buộc có mặt khi `decision_type = 'REQUEST_CHANGES'`)
   - `decided_at TIMESTAMPTZ NOT NULL`

5. **`job`** (Hàng đợi xử lý nền PostgreSQL)
   - `id UUID PRIMARY KEY`
   - `job_type VARCHAR(32) NOT NULL` (`RUN_EXTRACTION`)
   - `submission_version_id UUID NOT NULL UNIQUE REFERENCES submission_version(id)`
   - `job_status VARCHAR(24) NOT NULL` (`PENDING`, `RUNNING`, `SUCCEEDED`, `DEAD_LETTER`)
   - `attempt_count INT NOT NULL DEFAULT 0`, `max_attempts INT NOT NULL DEFAULT 3`
   - `available_at TIMESTAMPTZ NOT NULL DEFAULT NOW()`, `locked_until TIMESTAMPTZ`, `locked_by VARCHAR(64)`
   - `last_error_code VARCHAR(64)`, `last_error_message TEXT`
   - *Index:* `(job_status, available_at) WHERE job_status IN ('PENDING', 'RUNNING')` — tối ưu cho `FOR UPDATE SKIP LOCKED`.

6. **`outbox_event`** & **`sync_record`**
   - `outbox_event`: `id UUID PK`, `event_type` (`CASE_APPROVED_FOR_SYNC`, `CHANGE_REQUEST_CONFIRMED`), `aggregate_id UUID` (`expense_case_id`), `idempotency_key VARCHAR(128) UNIQUE NOT NULL` (VD: `sync:EXP-001:v2`), `payload JSONB NOT NULL`, `status` (`PENDING`, `DISPATCHED`, `FAILED`), `attempt_count INT`, `next_attempt_at TIMESTAMPTZ`.
   - `sync_record`: `id UUID PK`, `expense_case_id UUID NOT NULL REFERENCES expense_case(id)`, `submission_version_id UUID NOT NULL`, `idempotency_key VARCHAR(128) UNIQUE NOT NULL`, `target_system VARCHAR(32) DEFAULT 'GOOGLE_SHEETS'`, `external_row_ref VARCHAR(128)`, `sync_status VARCHAR(24)` (`SYNCED`, `SYNC_FAILED`), `n8n_execution_id VARCHAR(128)`, `error_detail TEXT`, `synced_at TIMESTAMPTZ`.

### 5.4. Sơ đồ Chuyển trạng thái Hồ sơ (`CaseProcessingStatus`)

```mermaid
stateDiagram-v2
    [*] --> SUBMITTED: Nộp ảnh v1
    SUBMITTED --> EXTRACTING: Worker nhận Job
    EXTRACTING --> READY_FOR_REVIEW: OCR + LLM thành công
    EXTRACTING --> EXTRACTION_FAILED: Hết lượt retry Cloud API
    EXTRACTION_FAILED --> READY_FOR_REVIEW: Chuyển sang chế độ nhập tay trên UI
    READY_FOR_REVIEW --> APPROVED: Người duyệt xác nhận đúng
    READY_FOR_REVIEW --> CHANGES_REQUESTED: Người duyệt yêu cầu bổ sung
    CHANGES_REQUESTED --> SUBMITTED: Người nộp tải ảnh v(n+1)
    APPROVED --> [*]
```

### 5.5. Hợp đồng API & Webhook chính (`COM-01`, `SEC-01..02`)

| Endpoint | Actor / AuthZ | Idempotency / Validation | Phản hồi chính |
|---|---|---|---|
| `POST /v1/cases` | `SUBMITTER` | Header `Idempotency-Key`; kiểm tra magic bytes (`JPEG/PNG/WEBP`), `size <= 10MB`. | `202` (tạo hồ sơ + job), `400` (ảnh hỏng/sai định dạng), `413` (quá lớn). |
| `POST /v1/cases/{case_id}/versions` | `SUBMITTER` (chính chủ) | Chỉ cho phép khi `processing_status == CHANGES_REQUESTED`. | `202` (tạo `version + 1`), `403` (khác chủ sở hữu), `409` (sai trạng thái). |
| `GET /v1/cases/{case_id}` | `SUBMITTER` (chính chủ) hoặc `REVIEWER` | Server-side object ownership check (`INV-06`). | `200` (chi tiết hồ sơ, các version, kết quả AI, tọa độ highlight), `403`/`404`. |
| `POST /v1/cases/{case_id}/reviews` | Chỉ `REVIEWER` | Khóa lạc quan theo `submission_version_id` để tránh duyệt nhầm bản cũ. | `200` (ghi `ReviewDecision` + `OutboxEvent`), `409` (phiên bản đã đổi/đã duyệt). |
| `POST /v1/webhooks/n8n/callbacks` | `n8n` (Xác thực chữ ký `X-ReceiptFlow-Signature` HMAC-SHA256) | Đối chiếu `idempotency_key` để nhận callback trùng không sinh lỗi. | `200` (cập nhật `SyncRecord` / trạng thái thông báo), `401` (sai chữ ký). |

### 5.6. Thiết kế AI Pipeline & Kỹ thuật Tối ưu từ Paper BigTech (Chế độ 100% Cloud API)

Vì toàn bộ quá trình suy luận chạy qua Cloud API từ máy Windows không có GPU, các kỹ thuật từ paper BigTech được chuyển hóa chính xác vào tầng tiền xử lý, cấu trúc prompt và tham số API:

1. **Tiền xử lý Hình học Biên lai & Tối ưu Pixel Budget (*FastVLM / Qwen2.5-VL Dynamic Resolution / PaddleOCR-VL VRFM*):**
   - Trước khi gửi ảnh qua mạng lên Cloud OCR hoặc Cloud VLM, hệ thống cắt viền thừa (nếu có biên rõ), xoay thẳng theo EXIF, nén JPEG chất lượng cao (`q=85`) và giới hạn cạnh dài theo cấu hình `max_image_side` (khảo sát trên tập Validation, mặc định `1600px` giữ nguyên tỉ lệ khung hình dài hẹp của biên lai).
   - **Tác dụng kép:** Giảm 60–80% dung lượng upload qua mạng Việt Nam đi quốc tế, đồng thời giảm mạnh số lượng vision tokens mà Cloud VLM tính phí và mất thời gian prefill (`TTFT`).
   - Với Cloud API của `PaddleOCR-VL`: truyền tham số tắt `use_chart_recognition=False` và `use_formula_recognition=False` để rút ngắn thời gian xử lý phía server.

2. **Tái tạo Bố cục Không gian 2D thành Văn bản có Mã dòng (*Microsoft DocLLM / LATIN-Prompt*):**
   - Module thuần Python `domain/spatial_layout.py` nhận danh sách `(text, polygon_or_bbox)` từ OCR API, sắp xếp và gom các hộp có tâm `Y` nằm trên cùng dòng ngang (dung sai theo chiều cao chữ) từ trái qua phải, chèn khoảng cách tương đối và đánh mã `[L01]`, `[L02]`...:
     ```text
     <untrusted_receipt_ocr>
     [L01] NHÀ SÁCH MINH AN
     [L02] Cầu Giấy, Hà Nội
     [L03] 15/11/2026 - 14:30
     [L08] Cộng tiền hàng:          185.000đ
     [L09] Tổng thanh toán:         185.000đ
     [L10] Tiền khách đưa:          200.000đ
     </untrusted_receipt_ocr>
     ```
   - **Chống Prompt Injection (`AI-13`):** Toàn bộ văn bản OCR nằm trong cặp thẻ `<untrusted_receipt_ocr>` kèm chỉ thị hệ thống coi nội dung bên trong thuần túy là dữ liệu văn bản cần trích xuất, bỏ qua mọi câu lệnh giả mạo in trên hóa đơn.

3. **Ép Khung JSON Tuyệt đối & Giảm nửa Output Tokens (*SGLang Jump-Forward / XGrammar Structured Outputs*):**
   - Gọi Cloud LLM / VLM với chế độ **Strict JSON Schema (`response_format` / `responseSchema`)** và `temperature = 0`. Hạ tầng của nhà cung cấp Cloud (OpenAI / Gemini / Together / Fireworks / SiliconFlow) sử dụng cơ chế Constrained Decoding để đảm bảo **0% lỗi cú pháp JSON**.
   - Thay vì bắt LLM chép lại đoạn văn bản bằng chứng dài, schema chỉ yêu cầu trả về mã dòng ngắn gọn:
     ```json
     {
       "seller": "Nhà sách Minh An",
       "seller_line_ids": ["L01"],
       "seller_address": "Cầu Giấy, Hà Nội",
       "seller_address_line_ids": ["L02"],
       "timestamp": "2026-11-15T14:30:00",
       "timestamp_line_ids": ["L03"],
       "total_cost_raw": "185.000đ",
       "total_cost_line_ids": ["L09"],
       "currency": "VND"
     }
     ```
   - Tầng Application ánh xạ ngược `"L09"` sang tọa độ bounding box gốc của OCR để Web UI vẽ khung sáng đối chiếu cho `REVIEWER` mà không tốn thêm 1ms suy luận nào.

4. **Kiểm chứng Số học Chéo & Chuẩn hóa Tiền Việt tại Domain (`domain/normalization.py` & `domain/verification.py`):**
   - Xử lý đặc thù tiền tệ Việt Nam (`185.000đ`, `185,000 VND`, `185.000,00`, lỗi OCR đọc nhầm chữ `O`/`o` thành số `0` hoặc dấu chấm/phẩy).
   - Quét các dòng tiền phụ trong văn bản OCR; nếu phát hiện nhiều mức tiền khác nhau hoặc công thức `tạm tính - giảm giá + thuế != tổng thanh toán`, hệ thống giữ nguyên dự đoán tốt nhất nhưng gắn cờ `AMBIGUOUS_AMOUNT` kèm danh sách các dòng tiền ứng viên để `REVIEWER` chú ý kiểm tra.

---

## 6. Kế hoạch DataOps, MLOps/LLMOps & AIOps (Tối ưu cho Cloud API + Data có sẵn)

1. **DataOps (Ưu tiên dữ liệu có sẵn — MC-OCR, SROIE, CORD):**
   - Viết bộ nạp chuẩn hóa nhãn của **MC-OCR** (4 trường `SELLER`, `ADDRESS`, `TIMESTAMP`, `TOTAL_COST`) và **SROIE / CORD** về cùng định dạng manifest nội bộ (`DatasetLoaderPort`).
   - Trước khi chạy bất kỳ lệnh benchmark nào gửi ảnh lên Cloud API, `DatasetPrivacyGate` kiểm tra trường `allow_external_api` của bộ dữ liệu trong `configs/evaluation.yaml`.
   - Phân tập cố định theo `group_id` (nhóm theo tên cửa hàng chuẩn hóa sơ bộ hoặc hash bố cục) thành `dev`, `val`, `test` để đánh giá khả năng tổng quát hóa sang cửa hàng mới.
2. **MLOps / LLMOps:**
   - Quản lý phiên bản prompt bằng SHA-256 tự động từ thư mục `prompts/`.
   - Chạy thực nghiệm đối chứng trên cùng tập ảnh với cùng bộ tính điểm (`CER` + Exact Match + P50/P95 Latency + Chi phí API thực tế tính từ usage metadata trả về của Cloud API).
3. **AIOps & Độ tin cậy Cloud API:**
   - Dùng `httpx.AsyncClient` duy trì kết nối HTTP/2 ấm (tránh tốn 150–300ms bắt tay TLS cho mỗi ảnh).
   - Xử lý thông minh mã `429 Too Many Requests` (đọc header `Retry-After`) và `502/503/504` với *exponential backoff + jitter* tối đa 3 lần trong tổng ngân sách thời gian cho phép.
   - Ghi nhận tỷ lệ `REVIEWER` sửa từng trường (`edited_fields`) làm thước đo chất lượng thực tế và phát hiện trôi dạt dữ liệu (drift).

---

## 7. Danh sách Dependency Đề xuất & Lộ trình Triển khai TDD (`Mục IX & XVII`)

### 7.1. Đề xuất Thư viện trong `pyproject.toml` (Chờ duyệt trước khi khởi tạo code)

Theo quy tắc **YAGNI & Mục IX**, mọi thư viện ngoài stdlib đều phải có lý do xác đáng:

| Nhóm | Package | Lý do bắt buộc cần | Vì sao không tự viết bằng stdlib? |
|---|---|---|---|
| **Runtime** | `pydantic` & `pydantic-settings` | Validate schema dữ liệu ở ranh giới API/Config/LLM JSON fail-fast. | Tự viết parser nested JSON + env validation dễ sót lỗi kiểu dữ liệu. |
| **Runtime** | `pyyaml` | Đọc file cấu hình tài nguyên `configs/*.yaml` tách khỏi code. | Python stdlib không có YAML parser (chỉ có `tomllib` / `json`). *(Có thể đổi sang `.toml` dùng sẵn `tomllib` của Python 3.12 nếu muốn bớt 1 thư viện!)* |
| **Runtime** | `httpx` | Gọi bất đồng bộ (`async`) kèm HTTP/2 connection pooling và timeout chi tiết tới Cloud OCR/LLM/n8n. | `urllib.request` trong stdlib là blocking đồng bộ và không hỗ trợ HTTP/2 pool. |
| **Runtime** | `Pillow` | Kiểm tra ảnh thật sự giải mã được (chống file hỏng), đọc kích thước/EXIF, cắt viền và resize giữ tỉ lệ trước khi gửi Cloud API. | Stdlib không giải mã/resize được JPEG/PNG/WEBP. |
| **Runtime** | `psycopg[binary,pool]` | Driver PostgreSQL thế hệ mới (psycopg3) hỗ trợ `async` thuần và connection pool nhẹ, chạy trực tiếp SQL tường minh (`SKIP LOCKED`) không làm rò rỉ ORM vào Domain. | Stdlib không có driver PostgreSQL. |
| **Runtime** | `fastapi` & `uvicorn` | Xây dựng Inbound HTTP API & Webhook callback nhận từ n8n (Giai đoạn 2–3). | `http.server` của stdlib không an toàn và không hỗ trợ async routing/OpenAPI cho production/MVP. |
| **Runtime** | `python-multipart` | Cần thiết để FastAPI nhận file ảnh upload (`multipart/form-data`). | Yêu cầu bắt buộc của FastAPI khi dùng `UploadFile`. |
| **Dev / Gate** | `pytest`, `pytest-asyncio`, `pytest-cov` | Chạy unit/integration/contract tests bất đồng bộ và đo coverage. | Công cụ chuẩn của Quality Gate Mục XIV. |
| **Dev / Gate** | `ruff`, `mypy` | Linter, formatter và kiểm tra kiểu dữ liệu tĩnh nghiêm ngặt (`--strict`). | Công cụ bắt buộc của Quality Gate Mục XIV. |

### 7.2. Lộ trình Triển khai theo Lát cắt Dọc (Vertical-Slice TDD Plan)

Mỗi lát cắt đều đi theo chu trình: **Duyệt chi tiết module nhạy cảm -> Viết Test trước -> Viết Code tối thiểu -> Refactor -> Chạy Quality Gate (`ruff`, `mypy`, `pytest`)**:

- **Slice 1 — Khởi tạo Khung Dự án & Core Domain:** Thiết lập `uv`, cấu hình `Settings` đọc `configs/` + `.env`, định nghĩa Value Objects, Entities, State Machine, chuẩn hóa `total_cost`/`timestamp` và thuật toán gom dòng không gian `[Lxx]` (kèm bộ unit test đầy đủ edge cases biên lai Việt Nam).
- **Slice 2 — Dataset Governance & Evaluation Metrics (Giai đoạn 0–1):** Triển khai `DatasetLoaderPort` cho MC-OCR / SROIE / CORD, cổng chặn `allow_external_api`, công thức tính `CER` & Exact Match, và `RunBenchmarkUseCase` chạy thử hoàn toàn với Fake AI Adapter trước.
- **Slice 3 — Cloud AI Adapters & Spike Benchmark (Giai đoạn 1):** Triển khai HTTP Adapters cho Pipeline A (`PaddleOCR-VL` Cloud + LLM), Pipeline B (`Direct VLM` Cloud), Pipeline C (`Unlimited-OCR` Cloud + LLM) kèm contract tests, timeout/retry và lệnh CLI xuất bảng đối chứng.
- **Slice 4 — Persistence PostgreSQL & Background Worker (Giai đoạn 2a):** Viết migration SQL, triển khai `PostgresUnitOfWork`, `SKIP LOCKED` `JobQueueAdapter`, lưu trữ ảnh và vòng lặp Worker xử lý bất đồng bộ.
- **Slice 5 — FastAPI Endpoints, Phân quyền & UI Duyệt (Giai đoạn 2b):** Mở các API nộp biên lai, nộp lại phiên bản mới, xem kết quả khoanh vùng `[Lxx]`, duyệt/yêu cầu bổ sung, kèm negative tests cho phân quyền (`SEC-02`).
- **Slice 6 — Transactional Outbox & Tích hợp n8n / Google Sheets (Giai đoạn 3):** Hoàn thiện đẩy `OutboxEvent` sang n8n, xác thực HMAC callback, kiểm thử đứt mạng và chống ghi trùng dòng trên Google Sheets.
