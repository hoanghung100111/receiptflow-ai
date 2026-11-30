# ADR-0003: Hàng đợi Job bằng PostgreSQL (`SKIP LOCKED`) và Transactional Outbox sang n8n

- **Trạng thái:** Accepted
- **Ngày:** 2026-11-30
- **Chủ sở hữu:** Chủ dự án ReceiptFlow AI
- **Rule IDs liên quan:** `CORE-02`, `CORE-04`, `CORE-05`, `DAT-01`, `DAT-10`, `COM-02`, `COM-03`, `ARC-03`

## 1. Bối cảnh
ReceiptFlow AI cần hai luồng xử lý bất đồng bộ tin cậy:
1. Chạy trích xuất AI trong nền sau khi người nộp tải ảnh lên (có thể mất vài giây đến hơn chục giây qua Cloud API).
2. Kích hoạt **n8n** sau khi người duyệt ra quyết định để gửi thông báo yêu cầu bổ sung hoặc cập nhật **Google Sheets** mà không làm mất sự kiện hay tạo dòng chi tiêu bị trùng khi đứt mạng giữa chừng.

## 2. Các phương án đã cân nhắc
1. **Option A — Dùng chính PostgreSQL làm cả kho nghiệp vụ, bảng `job` (`FOR UPDATE SKIP LOCKED` + lease timeout) và bảng `outbox_event`:**
   - Dùng driver `psycopg` thuần SQL phía dưới `UnitOfWorkPort`, `JobQueuePort`, `OutboxRepositoryPort`.
   - Khi duyệt, lưu `ReviewDecision` + cập nhật `ExpenseCase` + chèn `OutboxEvent` trong **cùng 1 transaction DB**.
   - n8n đối soát `expense_case_id` trên Google Sheets trước khi ghi dòng mới (upsert theo mã hồ sơ).
2. **Option B — Thêm Redis + Celery / RabbitMQ:** Tách message broker riêng ngoài PostgreSQL.
3. **Option C — Gọi trực tiếp webhook n8n đồng bộ ngay trong HTTP handler duyệt hồ sơ:** Đơn giản nhất nhưng nếu n8n/Sheets chậm hoặc lỗi sau khi DB đã commit (hoặc ngược lại) sẽ dẫn đến lệch trạng thái không tự phục hồi được (*dual-write problem*).

## 3. Quyết định
Chọn **Option A**.

## 4. Hệ quả & Đánh đổi
- **Tích cực:** Loại bỏ hoàn toàn bài toán dual-write giữa DB và message broker ngoài; giảm số lượng dịch vụ hạ tầng cần cài đặt và giám sát; giải thích rõ ràng cơ chế `SKIP LOCKED`, `lease_until` (thu hồi job treo khi worker crash) và `Transactional Outbox` khi bảo vệ đồ án/phỏng vấn.
- **Đánh đổi:** Worker polling định kỳ (ví dụ mỗi `0.5s – 1.0s`) tạo truy vấn nhẹ lên PostgreSQL và có độ trễ nhận job cỡ vài trăm mili-giây — hoàn toàn không đáng kể so với thời gian gọi Cloud OCR/LLM nhiều giây.

## 5. Ngưỡng xem xét lại (Revisit Triggers)
- Thông lượng job tăng vượt mức hàng trăm job/giây gây tranh chấp bảng `job` hoặc tăng I/O trên PostgreSQL chính — khi đó triển khai `Redis/RabbitMQJobQueueAdapter` thay thế dưới `JobQueuePort`.
