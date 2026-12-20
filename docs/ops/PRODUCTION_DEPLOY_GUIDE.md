# ReceiptFlow AI v3.x — Production Deployment & Cloud AI Key Setup Guide

## 1. Lấy khóa Cloud AI miễn phí trong 60 giây (Khuyên dùng khi chạy thử nội bộ)

ReceiptFlow AI gọi **100% Cloud AI API** chuẩn OpenAI-compatible, không cần GPU rời:

1. **Google AI Studio (Gemini 2.5 Flash — Free Tier nhanh nhất, chỉ cần 1 khóa duy nhất):**
   - Truy cập: https://aistudio.google.com/apikey
   - Đăng nhập tài khoản Google → bấm **Create API Key** → copy khóa (`AIza...`).
   - Dán vào `.env`:
     ```env
     VLM_API_KEY=AIza...
     LLM_API_KEY=AIza...
     ```
   - Khi dùng **Pipeline B (`B_direct_vlm`)**, chỉ cần duy nhất `VLM_API_KEY` (không cần PaddleOCR hay Unlimited-OCR key).
2. **Hóa đơn điện tử Việt Nam (`.xml` theo Thông tư 78/GDT):**
   - Chạy **100% deterministic không tốn API key** qua `GdtXmlInvoiceParserAdapter` (độ chính xác 100%, độ trễ < 5ms).

---

## 2. Cấu hình biến môi trường Production

```powershell
Copy-Item .env.example .env
```

Điền tối thiểu các giá trị bắt buộc trong `.env`:
- `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB`
- `API_AUTH_TOKENS_JSON` (hoặc bật `OIDC_ENABLED=true` kèm `OIDC_ISSUER`, `OIDC_AUDIENCE`, `OIDC_USERINFO_URL`)
- `N8N_WEBHOOK_SECRET` (chuỗi ngẫu nhiên $\ge 32$ ký tự)
- `RECEIPTFLOW_IMAGE` (pinned `@sha256` digest từ GHCR sau khi chạy CD workflow)
- Tùy chọn: `CHAT_PROVIDER=slack|teams|telegram` + `CHAT_NOTIFICATION_WEBHOOK_URL`

---

## 3. Triển khai Production bằng Docker Compose (PostgreSQL 16 + PgBouncer + Caddy TLS)

```powershell
docker compose -f docker/docker-compose.prod.yml --env-file .env up -d
```

Kiểm tra sức khỏe cụm:
- `GET http://<PUBLIC_DOMAIN>/health/ready` → `200 OK`
- Portal 3 (Admin): `https://<PUBLIC_DOMAIN>/admin` → kiểm tra **PostgreSQL 16 DBA Health**, **Master Data CRUD** (Phòng ban / Nhân sự / Chính sách duyệt), và **SRE Diagnostics**.
