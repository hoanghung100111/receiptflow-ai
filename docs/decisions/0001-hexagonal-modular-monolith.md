# ADR-0001: Áp dụng Kiến trúc Hexagonal trong Modular Monolith (Chưa dùng Microservices & LangGraph)

- **Trạng thái:** Accepted
- **Ngày:** 2026-11-30
- **Chủ sở hữu:** Chủ dự án ReceiptFlow AI
- **Rule IDs liên quan:** `CORE-02`, `CORE-07`, `ARC-01`, `SYS-01`, `CLEAN_CODE VII & XII`

## 1. Bối cảnh
ReceiptFlow AI vừa phải hỗ trợ quy trình nghiệp vụ nhiều điểm vào (Web API cho người nộp/người duyệt, Worker chạy nền, CLI chạy benchmark đánh giá), vừa phải hoán đổi linh hoạt 3 phương án trích xuất AI (Pipeline A, B, C) và bảo vệ các quy tắc nghiệp vụ tài chính nhạy cảm. Quy mô phát triển hiện tại là 1 kỹ sư trên môi trường MVP (`Profile P1 + AX`).

## 2. Các phương án đã cân nhắc
1. **Option A — Hexagonal Modular Monolith:** Chung 1 codebase với sự cô lập nghiêm ngặt `domain` -> `ports` <- `application` <- `adapters` (nối duy nhất tại `bootstrap.py`). API, Worker và CLI là 3 *inbound adapters* gọi chung tầng `application`.
2. **Option B — Tách Microservices (OCR Service, Extraction Service, Case Service, Sync Service):** Giao tiếp qua REST/gRPC và Message Broker riêng.
3. **Option C — Đưa LangGraph làm bộ điều phối chính của luồng xử lý:** Biểu diễn các bước OCR -> LLM -> Validation -> Human Review bằng state graph của framework.

## 3. Quyết định
Chọn **Option A (Hexagonal Modular Monolith)**; không tách microservices và chưa đưa LangGraph vào MVP.

**Lý do cốt lõi:**
- Luồng xử lý biên lai của MVP có thứ tự xác định rõ ràng (`OCR -> Trích xuất -> Kiểm tra -> Chờ duyệt -> Outbox n8n`), chưa có vòng lặp lập kế hoạch tự hành phức tạp cần tới LangGraph (`AI-17`).
- Hexagonal Ports cho phép cắm/rút 3 pipeline AI và chạy unit test toàn bộ Domain + Use Case bằng In-Memory Adapters trong vài mili-giây mà không dính vào PostgreSQL hay Cloud API.
- Tránh chi phí vận hành phân tán giả tạo (*resume-driven architecture*) khi chưa có nhiều nhóm phát triển độc lập.

## 4. Hệ quả & Đánh đổi
- **Tích cực:** Giữ nguyên giao dịch ACID trong một cơ sở dữ liệu PostgreSQL; tái sử dụng 100% logic chuẩn hóa và kiểm chứng giữa luồng Web thật và luồng CLI Benchmark.
- **Đánh đổi:** Đòi hỏi kỷ luật review nghiêm ngặt để không import nhầm thư viện hạ tầng vào `domain/` hoặc `application/` (kiểm soát tự động bằng test AST `tests/unit/test_architecture_invariants.py` và review PR).

## 5. Ngưỡng xem xét lại (Revisit Triggers)
- Tách tiến trình/service riêng khi và chỉ khi có yêu cầu autoscale độc lập do nghẽn CPU thực tế hoặc tách nhiều nhóm phát triển.
- Xem xét lại LangGraph nếu nghiệp vụ mở rộng sang tác nhân đa bước tự tra cứu danh mục kế toán, đối chiếu hợp đồng mua hàng nhiều tài liệu và tự động thương lượng bổ sung nhiều vòng.
