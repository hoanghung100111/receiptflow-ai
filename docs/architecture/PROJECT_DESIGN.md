# ReceiptFlow AI — Đặc tả Thiết kế Hệ thống & Kiến trúc Production Toàn diện (HLD & LLD v2.0)

- **Phiên bản:** `2.0.0`
- **Cập nhật:** `2026-12-20`
- **System Profile:** `P2-Ready Modular Monolith + Async Durable Worker` + `AX (AI/ML Governance Overlay)`
- **Kiến trúc phần mềm:** `Strict Hexagonal Architecture (Ports & Adapters)`

---

## 1. Bối cảnh, Mục tiêu Nâng cấp v2.0 & Phạm vi Nghiệp vụ

### 1.1. Bài toán thực tế & Bước nhảy vọt từ v1.0 sang v2.0
Trong quy trình hoàn ứng chi phí doanh nghiệp tại Việt Nam và khu vực Đông Nam Á, nhân viên nộp đa dạng loại chứng từ: từ hóa đơn điện tử định dạng `.xml` / `.pdf` theo chuẩn Tổng cục Thuế (`Quyết định 1450/QĐ-TCT`, `NĐ 123/2020/NĐ-CP`, `TT 78/2021/TT-BTC`, `NĐ 70/2025/NĐ-CP`), biên lai bán lẻ in mã QR từ máy tính tiền, ảnh chụp `.heic` từ iPhone, cho tới biên lai siêu thị dài chụp ghép nhiều tấm.

Phiên bản `v2.0` nâng cấp toàn diện hệ thống từ bản MVP tuyến tính đơn luồng lên kiến trúc Production chịu tải cao, không nghẽn Event Loop, có khả năng định tuyến thông minh và quan sát phân tán chuẩn công nghiệp:

| Trụ cột thiết kế | Hạn chế ở v1.0 | Giải pháp chuẩn hóa ở v2.0 |
|---|---|---|
| **Ingestion & Fast-Path** | Chỉ nhận 1 ảnh `JPEG/PNG/WEBP` nạp hết vào RAM; mọi ảnh đều tốn tiền gọi Cloud AI. | **Claim-Check Presigned Upload** hoặc **Chunked Stream 64KB** chặn trần `10 MiB`; hỗ trợ `JPEG/PNG/WEBP/HEIC/PDF` đa trang + ghép nhiều ảnh; **Fast-Path `< 10ms` (\$0 API)** giải mã trực tiếp `.xml` (`1450/QĐ-TCT`) và mã QR (`zxing-cpp`). |
| **Nghiệp vụ & Kiểm duyệt** | Chỉ có `APPROVE` / `REQUEST_CHANGES`; 100% duyệt tay; không phân trang cursor; chỉ check trùng `SHA-256`. | Đầy đủ trạng thái `REJECTED`, `WITHDRAWN`, `AUTO_APPROVE`; gom nhóm đợt hoàn ứng (`ExpenseReport`); **Soft-Lock Claim** chống 2 `REVIEWER` duyệt đè; **Keyset Cursor Pagination**; **Policy Engine** (Auto-Approve khoản nhỏ 0 rủi ro, kiểm tra `approval_limit_vnd` & chống tự duyệt `Four-Eyes`); **Chống gian lận 3 lớp** (`SHA-256` + `BIT(64)` Multi-Index Hamming + Semantic `(seller, date, total_cost)`). |
| **Persistence & Queue** | Duy trì song song SQLite làm suy thoái toàn bộ cột PostgreSQL về `TEXT`; thiếu FK Index; lease 60s < retry 108s gây chạy trùng. | **100% PostgreSQL 16 Native Types** (`UUIDv7` RFC 9562, `TIMESTAMPTZ`, `JSONB`, `NUMERIC(16,2)`, `BIT(64)`); SQL migrations có khóa `pg_advisory_lock`; `InMemoryAsyncPersistenceAdapter` cho unit/dev không cần Docker; hàng đợi `LISTEN / NOTIFY` + Partial Index `next_poll_at` + **OCR Step Checkpoint** + **Lease Heartbeat & Fencing Token (`lease_epoch`)**. |
| **Runtime, Sinks & Observability** | `async def` gọi Pillow + `psycopg` đồng bộ khóa cứng Event Loop; bắt buộc vòng qua `n8n`; telemetry in-memory bị split-brain giữa `api` và `worker`. | **100% Non-Blocking Async I/O** (`psycopg.AsyncConnectionPool`, `httpx[http2]`, `ORJSONResponse`, xử lý ảnh streaming `pyvips` trên Linux / `Pillow` threadpool fallback trên Windows). Tách riêng `ExtractionWorker` và `OutboxWorker`; **`DirectGoogleSheetsSyncAdapter`** mặc định + `HttpN8nWebhookAdapter` tùy chọn (ký HMAC kèm Timestamp chống replay 300s); **OpenTelemetry (`gen_ai.*` spans) + Prometheus `/metrics` + chuẩn lỗi RFC 9457**. |

---

## 2. Chỉ tiêu Phi chức năng (SLOs) & 12 Bất biến Hệ thống

### 2.1. Mục tiêu Độ trễ & Thông lượng
- **API Ingestion (`POST /v1/cases`):** Presigned commit `P95 < 100ms`; Multipart direct stream `P95 < 250ms` ở mức tải `50 concurrent requests`.
- **Fast-Path Deterministic (XML `1450/QĐ-TCT` / QR Code):** `P95 < 50ms`, chi phí Cloud AI = `\$0`.
- **Cloud AI Extraction & Worker Throughput:** `P50 < 4.5s`, `P95 < 11.0s`; một tiến trình `AsyncExtractionWorker` (`Semaphore=20`) đạt thông lượng `200–360 biên lai/phút`.
- **Độ tin cậy đồng bộ:** `0` sự kiện bị mất sau khi `COMMIT` quyết định duyệt; `0` dòng ghi trùng trên Google Sheets.

### 2.2. Mười Hai Bất biến Cốt lõi (`INV-01..12`)
1. **`INV-01` (Bất biến Lịch sử Phiên bản):** `SubmissionVersion` và `ExtractionRun` không bao giờ bị ghi đè; nộp lại luôn tăng `version_number = prev + 1`, bảo vệ bởi `UNIQUE (expense_case_id, version_number)`.
2. **`INV-02` (Fencing Token & OCR Step Checkpoint):** Hoàn tất `Job` bắt buộc khớp `WHERE job_id = $1 AND locked_by = $2 AND lease_epoch = $3`. Kết quả OCR bước 1 được lưu vào `job.checkpoint_json` để khi bước LLM retry không gọi lại Cloud OCR lần hai.
3. **`INV-03` (Giao dịch Nguyên tử Duyệt + Audit + Outbox):** Lưu `ReviewDecision`, `AuditEvent`, cập nhật `ExpenseCase` và chèn `OutboxEvent` trong cùng 1 transaction DB; không gọi HTTP ngoài khi giữ khóa DB.
4. **`INV-04` (Độc lập Trạng thái Xử lý và Đồng bộ):** `processing_status` hoàn toàn độc lập với `sync_status`.
5. **`INV-05` (Đúng Một Dòng Đích Kế Toán):** Khóa chặt bởi `UNIQUE (expense_case_id, target_system)` trên `sync_record` và `idempotency_key`.
6. **`INV-06` (Không Bịa Số Tiền & Điều kiện Auto-Approve Nghiêm ngặt):** Trường thiếu/mờ phải là `None` kèm `RiskFlag`. Chỉ `AUTO_APPROVE` khi `0 RiskFlag`, `base_total_cost_vnd <= auto_approve_limit_vnd`, và có bằng chứng đối chứng hợp lệ.
7. **`INV-07` (Phân quyền Đối tượng, Hạn mức & Chống Tự Duyệt):** Chỉ có 2 vai trò `SUBMITTER` và `REVIEWER`. `SUBMITTER` chỉ thao tác trên hồ sơ của mình; không ai được tự duyệt hồ sơ do chính mình nộp (`reviewer_user_id != submitter_user_id`); `REVIEWER` phải thỏa `base_total_cost_vnd <= approval_limit_vnd`.
8. **`INV-08` (Soft-Lock Claim):** Khi hồ sơ đang được một `REVIEWER` giữ khóa còn hạn (`claim_expires_at > NOW()`), người duyệt khác không thể duyệt đè trừ khi có quyền `can_force_reclaim`.
9. **`INV-09` (Cổng Bản quyền & Phân loại Dữ liệu Ngoại vi):** `PrivacyGatedPipelineAdapter` bọc ngoài mọi Cloud AI Adapter, chặn tuyệt đối tài liệu có `allow_external_api == False` trước khi mở kết nối mạng.
10. **`INV-10` (Chống Rò rỉ Tập Test & Tái lập Thực nghiệm):** Tập `test` khóa mặc định; `group_id` rời nhau 100% giữa các split; lưu cứng `prompt_sha256` và `config_sha256`.
11. **`INV-11` (Cách ly Untrusted Input):** Văn bản trên biên lai được escape và bọc trong `<untrusted_receipt_ocr>`, ép đầu ra qua Strict JSON Schema và kiểm chứng `evidence_line_ids`.
12. **`INV-12` (Trần Tài nguyên Cứng):** Chặn stream upload ngay khi vượt `max_upload_bytes` (`10 MiB`) và chặn ảnh vượt `max_decompressed_pixels` (`36MP` — chống Decompression Bomb).

---

## 3. Thiết kế Mức cao — High-Level Design (HLD)

```mermaid
flowchart TB
    subgraph ClientZone["Vùng Người dùng & Tích hợp Ngoài"]
        Sub["SUBMITTER (Web / Mobile)"]
        Rev["REVIEWER Console"]
        ExtN8N["External n8n (Optional)"]
    end

    subgraph EdgeZone["Vùng Biên Mạng & Lưu trữ Đối tượng"]
        Caddy["Caddy Reverse Proxy (Auto-TLS, HTTP/3, 10MB Body Cap)"]
        S3[("S3 / Cloudflare R2 / Local Dev Storage")]
    end

    subgraph AppZone["Vùng Ứng dụng ReceiptFlow AI (Hexagonal Monolith)"]
        API["Inbound: FastAPI Async + ORJSON + RFC 9457"]
        WrkAI["Inbound: AsyncExtractionWorker (Semaphore=20, LISTEN/NOTIFY)"]
        WrkOut["Inbound: AsyncOutboxWorker (Semaphore=10, LISTEN/NOTIFY)"]
        CLI["Inbound: Async Benchmark & DataOps CLI"]
        Core["Domain & Application Core (Pure Python Entities, Policy, Normalizer, Verifier, Scorer)"]
        Gate["Outbound Decorator: PrivacyGatedPipelineAdapter (INV-09)"]
    end

    subgraph DataZone["Vùng Dữ liệu & Quan sát"]
        PG[("PostgreSQL 16 (UUIDv7, TIMESTAMPTZ, JSONB, BIT(64) MIH, LISTEN/NOTIFY)")]
        OTel["OpenTelemetry (gen_ai.*) + Prometheus /metrics"]
    end

    subgraph CloudZone["Vùng Cloud AI & Đích Kế toán"]
        OCR["Cloud OCR (PaddleOCR-VL / Unlimited-OCR)"]
        LLM["Cloud LLM/VLM (Primary + Fallback)"]
        Sheets["Google Sheets Direct API v4"]
    end

    Sub & Rev --> Caddy --> API
    Sub & Rev <-->|"Presigned PUT/GET"| S3
    API & WrkAI & WrkOut & CLI --> Core
    Core <--> PG
    Core <--> S3
    Core --> Gate --> OCR & LLM
    WrkOut --> Sheets
    WrkOut -.-> ExtN8N
    ExtN8N -.->|"HMAC + Timestamp"| Caddy
    API & WrkAI & WrkOut -.-> OTel
```

---

## 4. Thiết kế Chi tiết — Low-Level Design (LLD)

### 4.1. Sơ đồ Chuyển trạng thái Hồ sơ (`CaseProcessingStatus`)

```mermaid
stateDiagram-v2
    [*] --> SUBMITTED: Nộp chứng từ v1
    SUBMITTED --> WITHDRAWN: SUBMITTER tự rút
    SUBMITTED --> EXTRACTING: Worker claim Job (lease_epoch++)
    EXTRACTING --> APPROVED: PolicyEngine = AUTO_APPROVE
    EXTRACTING --> READY_FOR_REVIEW: Cần REVIEWER duyệt
    EXTRACTING --> EXTRACTION_FAILED: Hết lượt retry Cloud AI
    EXTRACTION_FAILED --> READY_FOR_REVIEW: Chuyển sang chế độ Manual Fallback
    READY_FOR_REVIEW --> WITHDRAWN: SUBMITTER tự rút
    READY_FOR_REVIEW --> APPROVED: REVIEWER duyệt hợp lệ
    READY_FOR_REVIEW --> CHANGES_REQUESTED: REVIEWER yêu cầu bổ sung
    READY_FOR_REVIEW --> REJECTED: REVIEWER từ chối vĩnh viễn
    CHANGES_REQUESTED --> SUBMITTED: SUBMITTER nộp v(n+1)
    CHANGES_REQUESTED --> WITHDRAWN: SUBMITTER hủy hồ sơ
    APPROVED --> [*]
    REJECTED --> [*]
    WITHDRAWN --> [*]
```

### 4.2. Lược đồ Dữ liệu PostgreSQL 16 (`migrations/0001_init_v2.sql`)
- **`expense_report`**: Gom nhóm nhiều `ExpenseCase` theo chuyến công tác / đợt thanh toán.
- **`expense_case`**: Khóa chính `UUID` (UUIDv7), `case_code`, `expense_report_id`, `category_code`, `processing_status`, `sync_status`, `required_approval_tier`, `claimed_by_user_id`, `claim_expires_at`, `idempotency_key`; kèm Keyset Cursor Index `(created_at DESC, expense_case_id DESC)`.
- **`submission_version`**: Hỗ trợ `source_kind` (`IMAGE`, `MULTI_IMAGE`, `PDF`, `EINVOICE_XML`), `attachments_json JSONB`, `allow_external_api BOOLEAN`, `image_sha256 CHAR(64)`, `image_dhash BIT(64)` cùng 4 cột `dhash_b0..dhash_b3 SMALLINT GENERATED ALWAYS` phục vụ tìm kiếm khoảng cách Hamming theo nguyên lý Pigeonhole trong `< 1ms`.
- **`extraction_run`**: `UNIQUE (submission_version_id)`, lưu đủ 4 trường cốt lõi (`seller`, `seller_address`, `timestamp`, `total_cost` + `currency`) và các trường kế toán mở rộng (`seller_tax_id`, `invoice_number`, `tax_authority_code`, `subtotal_amount`, `discount_amount`, `tax_amount`, `exchange_rate_to_vnd`, `base_total_cost_vnd`), kèm Index chống trùng ngữ nghĩa `(seller_tax_id, invoice_number)` và `(lower(seller_normalized), receipt_date, total_cost_normalized)`.
- **`review_decision`**: Hỗ trợ `APPROVE`, `AUTO_APPROVE`, `REQUEST_CHANGES`, `REJECT` với ràng buộc `CHECK` bắt buộc ghi lý do khi từ chối hoặc yêu cầu sửa.
- **`job` & `outbox_event`**: Dùng cột hợp nhất `next_poll_at TIMESTAMPTZ` trên Partial Index `WHERE status IN ('PENDING', 'RUNNING')`, `lease_epoch BIGINT` (fencing token), `checkpoint_json JSONB` (lưu kết quả OCR bước 1), và `trace_parent VARCHAR(128)` (liên kết OpenTelemetry trace xuyên tiến trình).
- **`sync_record` & `audit_event`**: Khóa chống trùng `UNIQUE (expense_case_id, target_system)` và nhật ký kiểm toán bất biến.

### 4.3. Thuật toán Cốt lõi ở Tầng Domain & Ingestion
1. **Fast-Path Deterministic (`< 10ms`):**
   - Bộ đọc XML hóa đơn điện tử Việt Nam (`defusedxml` chống XXE) trích xuất chuẩn `1450/QĐ-TCT`: `DLHDon/TTChung` (`SHDon`, `NLap`, `DVTTe`, `TGia`), `NDHDon/NBan` (`Ten`, `MST`, `DChi`), `NDHDon/TToan` (`TgTCThue`, `TgTThue`, `TgTTTBSo`) và `MCCQT`.
   - Bộ đọc QR (`zxing-cpp`) quét nhanh ảnh/PDF đã thu nhỏ để lấy chuỗi định danh hóa đơn / VietQR trước khi gọi AI.
2. **Tiền xử lý Đa phương tiện Streaming:**
   - Hỗ trợ `JPEG`, `PNG`, `WEBP`, `HEIC/HEIF` (`pillow-heif`), `PDF` đa trang (`pypdfium2` ghép dọc tối đa 3 trang biên lai), và ghép nhiều ảnh biên lai dài.
   - Resize về `max_image_side_px` **trước khi** tính độ nét (`sharpness_score`) và `64-bit dHash`, ưu tiên `pyvips` trên Linux container và tự động fallback về `Pillow` trong threadpool trên Windows local.
3. **Deskewed Spatial Layout & ROI Elision:**
   - Xoay bù góc nghiêng trung vị từ polygon OCR, gom dòng theo tỷ lệ giao trục dọc (`IoU-Y >= 0.45`) chống trượt dòng trên biên lai chụp nghiêng, và rút gọn đoạn SKU ở giữa khi biên lai vượt quá `65` dòng.
4. **Chuẩn hóa NFC, Đối chiếu Đa dòng Thuế/Giảm giá & Đánh giá Đủ 4 Trường:**
   - Chuẩn hóa Unicode `NFC`, phát hiện nghi ngờ rớt chữ số `0` trên tiền Việt (`is_suspicious_scale`), cộng dồn `tax_total +=` và `discount_total +=` với khớp từ khóa có ranh giới từ Unicode.
   - Bộ chấm điểm `ReceiptEvaluationScorer` đo đầy đủ cả 4 trường (`seller`, `seller_address`, `timestamp`, `total_cost`), tách bạch `document_exact_match_4f` và `document_exact_match_core3`, tính phân vị độ trễ trên thời gian thực tế và chạy benchmark bất đồng bộ có JSONL checkpoint resume.
