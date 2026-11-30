# Runbook: Xử lý Sự cố Cloud AI API & Lỗi Đồng bộ n8n / Google Sheets

- **Chủ sở hữu:** Chủ dự án / Người vận hành ReceiptFlow AI
- **Rule IDs liên quan:** `CORE-05`, `CORE-08`, `REL-03`, `REL-04`, `ARC-03`

---

## Tình huống 1 — Cloud OCR / LLM API bị Timeout, Quá tải (`429`) hoặc Lỗi `5xx`

### 1. Triệu chứng quan sát được
- Hồ sơ đứng ở trạng thái `SUBMITTED` hoặc `EXTRACTING` lâu hơn bình thường (> 30 giây).
- Log cấu trúc ghi nhận tăng đột biến mã lỗi `AI_PROVIDER_RATE_LIMITED` hoặc `AI_PROVIDER_TIMEOUT` kèm `correlation_id`.
- Một số hồ sơ chuyển sang `EXTRACTION_FAILED` sau khi dùng hết `max_attempts = 3`.

### 2. Phân biệt nguyên nhân
- **`401 / 403`:** Hết hạn hoặc sai API Key trong `.env`, hoặc tài khoản hết hạn mức tín dụng (non-retryable — Worker dừng retry ngay để tránh khóa tài khoản).
- **`429 Too Many Requests`:** Gửi đồng thời vượt RPM/TPM của gói Cloud API.
- **`502 / 503 / Timeout`:** Sự cố phía nhà cung cấp Cloud AI hoặc đứt cáp mạng quốc tế.

### 3. Biện pháp giảm thiểu tức thời (Safe Mitigations)
1. **Không để kẹt quy trình nghiệp vụ:** Các hồ sơ `EXTRACTION_FAILED` tự động cho phép `REVIEWER` mở màn hình nhập tay 4 trường trực tiếp từ ảnh gốc và duyệt bình thường.
2. **Giảm áp lực gọi API:** Hạ thông số `worker_concurrency` và tăng `poll_interval_ms` trong `configs/app.yaml`, khởi động lại tiến trình Worker.
3. **Chuyển đổi dự phòng (Fallback Pipeline):** Nếu provider của Pipeline A bị sập kéo dài, đổi `active_pipeline` trong `configs/pipelines.yaml` sang Pipeline B (Direct VLM provider khác) mà không cần sửa code Python.
4. **Chạy lại các job lỗi sau khi mạng ổn định:** Dùng lệnh quản trị đặt lại `job_status = 'PENDING'`, `attempt_count = 0` cho các job ở `DEAD_LETTER` chưa được người duyệt xử lý tay.

---

## Tình huống 2 — Google Sheets đã ghi dòng thành công nhưng mất kết nối phản hồi về Backend (hoặc n8n lỗi giữa chừng)

### 1. Triệu chứng quan sát được
- Hồ sơ đã ở `processing_status = APPROVED` nhưng `sync_status` vẫn giữ `PENDING_SYNC` hoặc `SYNC_FAILED`.
- Bảng `outbox_event` có sự kiện quá hạn hoặc tăng `attempt_count`.

### 2. Cơ chế bảo vệ toàn vẹn dữ liệu & Đối soát chống ghi trùng
1. **Trạng thái duyệt luôn được bảo toàn:** Quyết định `APPROVED` của người duyệt đã nằm an toàn trong PostgreSQL (`INV-02`, `INV-03`); người duyệt **không** phải duyệt lại.
2. **Quy trình đối soát trong n8n khi nhận sự kiện phát lại (Redrive):**
   - Bước 1 trong workflow n8n: Tìm kiếm cột `expense_case_id` trên Google Sheets trước khi thực hiện thao tác ghi.
   - Nếu **đã tồn tại** dòng mang `expense_case_id` đó: chỉ cập nhật (Update) đúng dòng hiện hữu với dữ liệu của `approved_version` mới nhất rồi gọi lại webhook callback báo `SYNCED`.
   - Nếu **chưa tồn tại**: mới thực hiện chèn dòng mới (Append) kèm `expense_case_id` và `idempotency_key`.
3. **Kiểm tra thủ công sau sự cố:** Đối chiếu danh sách các hồ sơ `APPROVED` nhưng `sync_status != 'SYNCED'` trong PostgreSQL với cột `expense_case_id` trên Google Sheets để xác nhận không thiếu và không trùng dòng nào.

---

## Tình huống 3 — Lộ API Key hoặc Webhook Secret (`SEC-03`)

1. Thu hồi (Revoke) ngay lập tức khóa Cloud AI API hoặc `N8N_WEBHOOK_SECRET` trên trang quản trị nhà cung cấp / n8n.
2. Sinh khóa mới, cập nhật vào `.env` cục bộ/server (tuyệt đối không commit `.env`).
3. Rà soát lịch sử git và log ứng dụng để đảm bảo không có secret nào từng bị ghi ra log hoặc đẩy lên repository.
