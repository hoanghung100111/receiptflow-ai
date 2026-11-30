# ADR-0002: Thực thi AI 100% qua Cloud API kết hợp Spatial Line Grouping `[Lxx]` và Strict JSON Schema

- **Trạng thái:** Accepted
- **Ngày:** 2026-11-30
- **Chủ sở hữu:** Chủ dự án ReceiptFlow AI
- **Rule IDs liên quan:** `CORE-01`, `CORE-06`, `REL-03`, `AI-02`, `AI-03`, `AI-13`

## 1. Bối cảnh
Khảo sát môi trường phát triển thực tế cho thấy máy cá nhân chạy Windows chưa có NVIDIA GPU rời. Đồng thời, dự án cần so sánh thực nghiệm công bằng 3 phương án:
- **Pipeline A:** `PaddleOCR-VL` → `LLM`
- **Pipeline B:** `Direct VLM` → `JSON`
- **Pipeline C:** `Unlimited-OCR` → `LLM`

Ngoài ra, bài toán biên lai bán lẻ tiếng Việt có hai điểm nghẽn thực tế: (1) độ trễ mạng + thời gian sinh token khi gọi Cloud API, và (2) hiện tượng đọc đúng chữ nhưng chọn nhầm `total_cost` giữa các dòng *Tạm tính, Chiết khấu, Tổng thanh toán, Tiền khách đưa*.

## 2. Các phương án đã cân nhắc
1. **Option A — Gọi 100% qua Cloud API qua Outbound Adapters + Tối ưu tiền xử lý/prompt từ nghiên cứu BigTech:**
   - Nén/resize ảnh giữ tỉ lệ khung hình biên lai trước khi gửi mạng (giảm payload và số vision tokens theo hướng *FastVLM / Dynamic Resolution*).
   - Tắt các nhánh không liên quan biên lai (Formula/Chart) khi gọi API `PaddleOCR-VL`.
   - Gom các hộp OCR theo tung độ `Y` thành từng dòng ngang gắn mã `[L01]..[Lnn]` (*LATIN-Prompt / DocLLM spatial verbalization*), bọc trong thẻ `<untrusted_receipt_ocr>`.
   - Bật **Strict JSON Schema** (Constrained Decoding phía Cloud) và chỉ yêu cầu LLM trả mã dòng bằng chứng `"Lxx"` thay vì chép lại văn bản dài.
2. **Option B — Chạy model cục bộ trên CPU:** Quá chậm (hàng chục giây đến vài phút/ảnh cho VLM 0.9B+), không phản ánh môi trường triển khai thực tế.
3. **Option C — Phụ thuộc bắt buộc vào notebook Colab thủ công:** Khó tích hợp liền mạch vào luồng Web UI + Worker bất đồng bộ trên máy phát triển.

## 3. Quyết định
Chọn **Option A**. Thiết kế `OcrEnginePort`, `StructuredExtractorPort` và `ExtractionPipelinePort` giao tiếp bất đồng bộ qua `httpx` (HTTP/2 keep-alive pool) tới Cloud APIs.

## 4. Hệ quả & Đánh đổi
- **Tích cực:** Phát triển và demo trọn vẹn ngay trên máy không có GPU; độ trễ sinh JSON giảm nhờ giảm vision tokens đầu vào, giảm một nửa output tokens (chỉ trả mã `[Lxx]`) và loại bỏ lỗi cú pháp JSON. Dễ dàng vẽ khung đối chiếu trực quan trên ảnh gốc cho người duyệt từ tọa độ của `[Lxx]`.
- **Đánh đổi:** Phát sinh chi phí API theo lượt gọi, phụ thuộc chất lượng mạng Internet và giới hạn rate-limit (`429`) của nhà cung cấp; không đo được chỉ số `VRAM đỉnh` cục bộ (báo cáo sẽ ghi trung thực cấu hình Cloud API đã dùng theo `CORE-12`).
- ** Khả năng mở rộng:** Nhờ `ExtractionPipelinePort`, nếu sau này thuê máy chủ có GPU riêng chạy `vLLM`/`SGLang` (kèm *XGrammar* và *Prompt Lookup Decoding*), chỉ cần thêm Adapter mới ở `adapters/outbound/` mà không sửa Use Case.

## 5. Ngưỡng xem xét lại (Revisit Triggers)
- Chi phí Cloud API vượt ngân sách vận hành khi lượng biên lai tăng cao, hoặc yêu cầu bảo mật doanh nghiệp cấm gửi ảnh chứng từ ra khỏi mạng nội bộ (on-premise). Khi đó chuyển sang self-hosted `SGLang`/`vLLM` qua đúng các Port hiện có.
