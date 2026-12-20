# ADR-0005: Nâng cấp lên Kiến trúc v2.0 — Async PostgreSQL 16 Native, Fast-Path XML/QR, Multi-Index dHash, Direct Sinks & OpenTelemetry

- **Trạng thái:** Accepted
- **Ngày:** 2026-12-20
- **Chủ sở hữu:** Chủ dự án ReceiptFlow AI
- **Rule IDs liên quan:** `CORE-02`, `CORE-04..09`, `FND-01..02`, `SCL-03`, `DAT-01..02`, `DAT-07`, `DAT-10..11`, `COM-01..03`, `REL-01..04`, `SEC-01..03`, `AI-01..06`, `AI-13..15`

## 1. Bối cảnh
Qua kiểm toán đồ thị kiến trúc (`Graphify` AST Knowledge Graph) và đánh giá chịu tải thực tế trên phiên bản `v1.0`, ba nhóm điểm nghẽn lớn đã được xác định:
1. **Nghiệp vụ chưa sát thực tế doanh nghiệp:** Thiếu nhánh đọc nhanh hóa đơn điện tử Việt Nam (`.xml` theo `1450/QĐ-TCT`, mã QR, ảnh iPhone `.heic`, `.pdf` nhiều trang), thiếu trạng thái `REJECTED`/`WITHDRAWN`, thiếu khóa nhận duyệt (`Soft-Lock Claim`), thiếu phân trang cursor, thiếu tự động duyệt khoản nhỏ không rủi ro (`PolicyEngine`), và chưa khai thác `image_dhash` để bắt ảnh chụp lại.
2. **Over-engineering & Under-engineering ở tầng hạ tầng:** Việc bảo trì song song `SQLite` và `PostgreSQL` khiến schema Postgres bị hạ cấp toàn bộ xuống `TEXT` và thiếu index khóa ngoại; bộ thu thập `TelemetryAggregator` in-memory nằm trong `domain/` gây lỗi split-brain giữa container `api` và `worker`; `Dockerfile` chạy qua `sh -c` không nhận `SIGTERM` và healthcheck worker luôn trả `0`.
3. **Điểm nghẽn độ trễ & thông lượng:** Các endpoint `async def` gọi trực tiếp Pillow và `psycopg` đồng bộ làm nghẽn Event Loop; worker đơn luồng `concurrency=1` gộp chung AI và Outbox kèm thời gian lease `60s` nhỏ hơn tổng thời gian retry `108s` không có fencing token.

## 2. Quyết định
1. **Chuẩn hóa Persistence & Hàng đợi Bền vững:** Loại bỏ nhánh SQLite trong code vận hành; sử dụng **PostgreSQL 16 Native Types** (`UUIDv7` RFC 9562, `TIMESTAMPTZ`, `JSONB`, `BIT(64)` kèm 4 cột chia mảnh Multi-Index Hashing `dhash_b0..b3`) qua `psycopg.AsyncConnectionPool`, kết hợp `LISTEN / NOTIFY`, `lease_epoch` fencing token và `checkpoint_json` lưu kết quả OCR bước 1. Giữ `InMemoryAsyncPersistenceAdapter` nhẹ phục vụ Unit Test và chế độ chạy thử local không cần Docker.
2. **Bất đồng bộ Toàn phần & Tách Vùng Lỗi Worker:** Chuyển toàn bộ HTTP handlers và Use Cases sang non-blocking `async/await` (`ORJSONResponse`, lỗi chuẩn RFC 9457, chunked upload guard `10 MiB`, Presigned S3/R2 SigV4 URLs); tách `AsyncExtractionWorker` và `AsyncOutboxWorker` với semaphore độc lập và lease heartbeat.
3. **Fast-Path Deterministic & Tiền xử lý Streaming:** Quét `.xml` (`1450/QĐ-TCT` bằng `defusedxml`) và mã QR (`zxing-cpp`) trong `< 10ms` trước khi gọi Cloud AI; hỗ trợ `.heic`, `.pdf` đa trang và ghép ảnh; ưu tiên `pyvips` trên Linux container và tự động fallback sang `Pillow` trong threadpool trên Windows.
4. **Đa Đích Đồng Bộ & Quan Sát Chuẩn OpenTelemetry:** Bổ sung `DirectGoogleSheetsSyncAdapter` làm đích đồng bộ mặc định 1 chặng (biến `n8n` thành adapter tùy chọn có ký HMAC kèm Timestamp chống replay 300s); gỡ bỏ telemetry tự chế khỏi `domain/`, thay bằng `OpenTelemetry` (`gen_ai.*` spans + `traceparent` qua DB queue) và `prometheus-client` xuất `/metrics` trên từng tiến trình.

## 3. Hệ quả & Đánh đổi
- **Tích cực:** Giải phóng hoàn toàn Event Loop, tăng 20x–30x thông lượng worker trên cùng 1 vCPU, loại bỏ lỗi chạy trùng tốn gấp đôi phí Cloud API, xóa bỏ lỗi split-brain giám sát, và đáp ứng trọn vẹn quy trình chứng từ thực tế tại Việt Nam.
- **Đánh đổi:** Tầng Use Case và Port chuyển sang hợp đồng `async def` (cần `pytest-asyncio` cho bộ kiểm thử), được kiểm soát chặt qua kế hoạch nâng cấp từng lát cắt dọc và cổng CI tự động trên PostgreSQL 16 thật.
