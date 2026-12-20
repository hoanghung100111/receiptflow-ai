# ReceiptFlow AI — Live Cloud AI Benchmark & STP Calibration Guide

## 1. Chạy Benchmark 1 lệnh (sau khi điền `VLM_API_KEY` vào `.env`)

```powershell
# 1) Nạp dữ liệu chuẩn ICDAR2019-SROIE (CC-BY-4.0)
uv run receiptflow import-sroie --train-limit 60 --test-limit 20

# 2) Chạy Pipeline B (Direct VLM — Gemini 2.5 Flash) trên tập validation
uv run receiptflow benchmark --pipeline B_direct_vlm --split val

# 3) Chạy cổng kiểm định MLOps Promotion Gate
uv run receiptflow mlops-gate
```

## 2. Ước tính chi phí & độ trễ thực tế trên 1.000 hóa đơn

| Luồng xử lý | Tỷ trọng dự kiến (DN Việt Nam) | Độ trễ P95 | Chi phí / 1.000 hóa đơn |
|---|---|---|---|
| **Fast-Path GDT XML (`.xml` TT78)** | ~50–65% (hóa đơn công ty/email AP) | < 5 ms | **\$0.00** (100% deterministic) |
| **Pipeline B (`Gemini 2.5 Flash` Direct VLM)** | ~35–50% (hóa đơn giấy/ảnh chụp) | ~1.8 – 3.5 s | ~\$0.15 – \$0.35 (Free Tier miễn phí quota đầu) |
| **Pipeline A (`PaddleOCR-VL` → LLM)** | Hóa đơn siêu dài / nhiều cột | ~3.0 – 5.5 s | ~\$0.40 – \$0.80 |

## 3. Quy trình hiệu chuẩn ngưỡng Tự duyệt (STP `auto_approve`)

1. Giữ `auto_approve_enabled = false` trong 2 tuần đầu vận hành nội bộ để thu thập **Human Correction Rate** thực tế trên Portal 2.
2. Chỉ bật `auto_approve_enabled = true` (ngưỡng khởi đầu `200,000 VND`) khi thỏa đồng thời:
   - `total_cost_exact_match >= 0.98` trên tập hóa đơn Việt Nam nội bộ.
   - `human_correction_rate < 0.05`.
   - Đã bật kiểm tra `validate_vietnam_mst` (MST checksum) và đối soát 2 chiều Pre-Spend Budget.
