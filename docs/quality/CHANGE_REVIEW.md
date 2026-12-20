# Checklist Kiểm định Thay đổi & Bàn giao (PR & Task Quality Gate)

Áp dụng bắt buộc cho mọi lát cắt tính năng (Vertical Slice) trong **ReceiptFlow AI** theo chuẩn Hexagonal Architecture, System Design và Quality Gates của dự án.

---

## 1. Bối cảnh & Ngôn ngữ chung
- [ ] Thay đổi bám sát phạm vi Slice đã thống nhất; không tự ý refactor file ngoài phạm vi.
- [ ] Mọi tên class, hàm, biến, bảng, trường JSON dùng đúng **Ubiquitous Language** của dự án (`ExpenseCase`, `SubmissionVersion`, `ExtractionRun`, `ReviewDecision`, `Job`, `OutboxEvent`, `SyncRecord`, `seller`, `seller_address`, `timestamp`, `total_cost`).

## 2. Phân tầng Hexagonal & Kiến trúc Sạch
- [ ] `src/receiptflow/domain/` không import bất kỳ thư viện ngoài stdlib nào.
- [ ] `src/receiptflow/application/` chỉ import `domain` và `ports`.
- [ ] Mỗi `Adapter` chỉ triển khai đúng hợp đồng `Port` tương ứng, không chứa `if/else` quyết định nghiệp vụ và không gọi trực tiếp Adapter khác.
- [ ] Duy nhất `src/receiptflow/bootstrap.py` lắp ghép các Adapter cụ thể.
- [ ] Mỗi file `.py` chỉ phục vụ một trách nhiệm gắn kết; docstring đầu file là **1 câu duy nhất không chứa chữ `"và"` / `"and"`**; không tạo file `utils.py` / `helpers.py`.
- [ ] Toàn bộ cấu hình (`configs/`), prompt (`prompts/`) và biến bí mật (`.env`) nằm ngoài `src/`.

## 3. Kiểm soát Module Nhạy cảm, Bảo mật & Độ tin cậy
- [ ] Nếu chạm tới **Module nhạy cảm** (chuẩn hóa `total_cost`, chỉ số `CER`/Exact Match, cổng bản quyền `allow_external_api`, phân quyền `SUBMITTER`/`REVIEWER`, hoặc đối soát chống trùng Sheets), đã trình bày chi tiết implementation và được chủ dự án duyệt.
- [ ] Văn bản OCR được cách ly như dữ liệu không đáng tin (`<untrusted_receipt_ocr>`), không thể ghi đè chỉ dẫn hệ thống.
- [ ] Mọi lệnh gọi mạng (`httpx`) đều có timeout hữu hạn, phân loại lỗi retryable/non-retryable và giới hạn số lần thử lại.
- [ ] Không có `print()`, không có `except Exception: pass` nuốt lỗi, không log API key hoặc dữ liệu nhạy cảm.

## 4. Bằng chứng TDD & Quality Gate Thực tế (`CORE-12`)
- [ ] Test được viết **trước** implementation cho mọi logic nghiệp vụ mới.
- [ ] Đã chạy thực tế bằng `uv` và ghi nhận kết quả thật (không điền giả `"PASS"`):
  - `uv run ruff check .`
  - `uv run ruff format --check .`
  - `uv run mypy src`
  - `uv run pytest`
- [ ] Mọi phần chưa thể chạy thật (do thiếu DB thật hoặc API key thật tại thời điểm kiểm tra) được ghi rõ `NOT RUN` kèm lý do minh bạch.
