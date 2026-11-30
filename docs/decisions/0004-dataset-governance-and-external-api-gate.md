# ADR-0004: Chốt `jsdnrs/ICDAR2019-SROIE` (`CC-BY-4.0`) làm Bộ Benchmark Chính & Mở rộng MC-OCR có Kiểm soát Bản quyền

- **Trạng thái:** Accepted (Updated for SROIE Primary Benchmark)
- **Ngày:** 2026-11-30
- **Chủ sở hữu:** Chủ dự án ReceiptFlow AI
- **Rule IDs liên quan:** `CORE-12`, `AI-01`, `AI-03`, `AI-06`

## 1. Bối cảnh
Khảo sát thực tế các nguồn dữ liệu công khai cho thấy:
1. **`jsdnrs/ICDAR2019-SROIE` trên Hugging Face:** Gồm **987 ảnh biên lai bán lẻ thực tế** (`train = 626`, `test = 361`), giấy phép công khai **`CC-BY-4.0`**, có ảnh JPEG nguyên tờ đi kèm nhãn `entities` khớp trực tiếp 1–1 với 4 trường của ReceiptFlow AI (`company -> seller`, `address -> seller_address`, `date -> timestamp`, `total -> total_cost`), đồng thời đính kèm cả `words` + `bboxes` chuẩn của từng vùng chữ.
2. **`MC-OCR 2021` (Biên lai tiếng Việt):** Phù hợp trực tiếp với bối cảnh tiếng Việt nhưng trang chính thức yêu cầu đăng ký thỏa thuận sử dụng, còn các bản tải lẻ trên Hugging Face bị khuyết ảnh gốc hoặc lỗi schema.

## 2. Quyết định
1. **Chốt `jsdnrs/ICDAR2019-SROIE` (`CC-BY-4.0`) làm bộ dữ liệu khởi đầu và benchmark chính thức:**
   - Nạp trực tiếp qua HTTPS bằng `HuggingFaceSroieImporterAdapter` (`uv run receiptflow import-sroie`) không cần thêm thư viện ngoài.
   - Trên `626` ảnh `train`, gom `group_id` theo chuỗi cửa hàng chuẩn hóa (ví dụ gom mọi chi nhánh `MR D.I.Y.` vào cùng một nhóm) để chia thành tập `dev` (~80%) và `val` (~20%) **không rò rỉ cửa hàng** (`DataQualityAuditor`).
   - Giữ nguyên `361` ảnh `test` chính thức của cuộc thi ICDAR 2019 ở trạng thái khóa (`--unlock-final-test`).
   - Bổ sung **Pipeline D (`D_oracle_ocr_llm`)**: Đưa trực tiếp `words` + `bboxes` chuẩn của SROIE qua bộ gom dòng `[Lxx]` vào Cloud LLM để đo sai số thuần của bước trích xuất LLM tách rời khỏi sai số OCR.
2. **Định vị trung thực phạm vi ngôn ngữ & Tiền tệ (`CORE-12`):**
   - Nâng cấp chuẩn hóa `total_cost` lên `Decimal` chính xác cho cả tiền tệ thập phân 2 chữ số (`60.30 MYR` của SROIE) lẫn tiền nguyên phân tách hàng nghìn 3 chữ số (`185.000đ VND` của Việt Nam).
   - Khi báo cáo kết quả trên SROIE, trình bày rõ đây là kết quả trên **biên lai tiếng Anh (Malaysia)** của chuẩn ICDAR 2019; **không** dùng số liệu SROIE để tuyên bố độ chính xác trên tiếng Việt. Khi có quyền sử dụng hợp lệ bộ **MC-OCR** (hoặc mẫu tiếng Việt tự thu thập có sự đồng ý), nạp vào manifest riêng và báo cáo thành bảng độc lập.

## 3. Hệ quả
- Dự án có ngay dữ liệu thật, giấy phép sạch (`CC-BY-4.0`), chạy benchmark tức thì với Cloud API hợp pháp (`allow_external_api = true`), và có thêm nhánh Ablation `Oracle OCR -> LLM` rất thuyết phục khi bảo vệ kỹ thuật.
