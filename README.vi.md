# ReceiptFlow AI

**Hệ thống trích xuất thông tin biên lai và tự động hóa quy trình duyệt chi tiêu có người kiểm soát.**

Tiếng Việt · [English](./README.md)

![Python](https://img.shields.io/badge/python-3.12-blue)
![Architecture](https://img.shields.io/badge/architecture-hexagonal-informational)
![Package manager](https://img.shields.io/badge/deps-uv-purple)
![Type checked](https://img.shields.io/badge/mypy-strict-success)
![Coverage](https://img.shields.io/badge/coverage-85.65%25-success)
![Dataset](https://img.shields.io/badge/dataset-ICDAR2019--SROIE%20(CC%20BY%204.0)-orange)

> [!IMPORTANT]
> **Trạng thái: bản MVP kỹ thuật, chưa chạy benchmark mô hình.**
> Hệ thống, luồng dữ liệu, bộ đánh giá và các cổng kiểm định chất lượng đã được xây dựng và kiểm thử.
> **Chưa có số liệu độ chính xác, độ trễ hay chi phí của các pipeline Cloud OCR/LLM/VLM**, vì cần API key trả phí để chạy.
> Mọi con số trong tài liệu này đều do lệnh thật chạy trên máy phát triển sinh ra. Phần nào chưa đo được ghi rõ là *chưa chạy*.

---

## Mục lục

1. [Dự án làm gì](#1-dự-án-làm-gì)
2. [Phạm vi và lưu ý về ngôn ngữ](#2-phạm-vi-và-lưu-ý-về-ngôn-ngữ)
3. [Dữ liệu và trích dẫn](#3-dữ-liệu-và-trích-dẫn)
4. [Benchmark: đã đo gì, chưa đo gì](#4-benchmark-đã-đo-gì-chưa-đo-gì)
5. [Kiến trúc hệ thống](#5-kiến-trúc-hệ-thống)
6. [Các pipeline trích xuất AI](#6-các-pipeline-trích-xuất-ai)
7. [Quy trình nghiệp vụ và mô hình dữ liệu](#7-quy-trình-nghiệp-vụ-và-mô-hình-dữ-liệu)
8. [Cấu trúc thư mục](#8-cấu-trúc-thư-mục)
9. [Chạy nhanh (local, không Docker, không GPU)](#9-chạy-nhanh-local-không-docker-không-gpu)
10. [Cấu hình và môi trường](#10-cấu-hình-và-môi-trường)
11. [Tham chiếu CLI](#11-tham-chiếu-cli)
12. [Tham chiếu HTTP API](#12-tham-chiếu-http-api)
13. [Tích hợp n8n và Google Sheets](#13-tích-hợp-n8n-và-google-sheets)
14. [Triển khai Docker: dev, staging, production](#14-triển-khai-docker-dev-staging-production)
15. [DataOps, MLOps và AIOps](#15-dataops-mlops-và-aiops)
16. [Kiểm thử và cổng chất lượng](#16-kiểm-thử-và-cổng-chất-lượng)
17. [CI/CD](#17-cicd)
18. [Bảo mật và xử lý dữ liệu](#18-bảo-mật-và-xử-lý-dữ-liệu)
19. [Hạn chế đã biết và việc còn mở](#19-hạn-chế-đã-biết-và-việc-còn-mở)
20. [Lộ trình](#20-lộ-trình)
21. [Tài liệu tham khảo](#21-tài-liệu-tham-khảo)
22. [Giấy phép và ghi nguồn](#22-giấy-phép-và-ghi-nguồn)

---

## 1. Dự án làm gì

Ở một công ty nhỏ, nhân viên chụp ảnh biên lai sau khi chi tiền. Sau đó phải có người đọc từng ảnh, gõ thông tin vào bảng tính, và hỏi lại khi ảnh bị mờ. ReceiptFlow AI tự động hóa phần đọc và điều phối, nhưng mọi bản ghi vẫn do con người duyệt.

Dự án gồm hai phần được thiết kế cùng nhau:

| Phần | Làm gì | Phù hợp nhất với |
|---|---|---|
| **Trích xuất AI** | Đọc ảnh biên lai, trích 4 trường `seller`, `seller_address`, `timestamp`, `total_cost` (kèm `currency`). So sánh 4 thiết kế pipeline trên cùng dữ liệu, cùng thước đo. | Vị trí AI Engineer |
| **Tự động hóa quy trình** | Nộp biên lai, nộp lại có phiên bản, người duyệt chấp thuận hoặc yêu cầu bổ sung, đồng bộ sang Google Sheets qua n8n mà không ghi trùng. | Vị trí AI Automation |

**Ví dụ từ đầu đến cuối**

1. Nhân viên tải ảnh biên lai kèm mục đích ("Mua vật tư cho nhóm"). API trả `202 Accepted` ngay và tạo `ExpenseCase` phiên bản 1.
2. Worker chạy nền gọi Cloud OCR và LLM, chuẩn hóa các trường, gắn cờ rủi ro như `AMBIGUOUS_AMOUNT` hay `LOW_IMAGE_CLARITY`.
3. Người duyệt xem ảnh cạnh các trường đã trích. Mỗi trường trỏ về đúng dòng OCR (`[L05]`) mà nó được lấy ra.
4. Người duyệt chấp thuận (giá trị đã sửa được lưu lại) hoặc yêu cầu chụp lại.
5. n8n ghi một dòng vào Google Sheets (khóa theo `expense_case_id`, nên chạy lại không tạo dòng trùng) hoặc gửi thông báo cho nhân viên.
6. Ảnh nộp lại trở thành phiên bản 2 của cùng hồ sơ. Phiên bản 1 và lịch sử vẫn được giữ.

---

## 2. Phạm vi và lưu ý về ngôn ngữ

> [!WARNING]
> Bộ dữ liệu benchmark chính, **ICDAR2019-SROIE, là biên lai tiếng Anh tại Malaysia** (tiền tệ MYR).
> Kết quả trên SROIE chỉ phản ánh chất lượng **trên SROIE**. **Không được** dùng nó làm bằng chứng về độ chính xác trên biên lai tiếng Việt.

| Trong phạm vi MVP | Ngoài phạm vi |
|---|---|
| Một ảnh biên lai bán lẻ mỗi lần nộp | Hóa đơn VAT nhiều trang, hóa đơn điện tử PDF |
| 4 trường: người bán, địa chỉ, ngày/giờ, tổng tiền | Trích từng dòng hàng (SKU) |
| Người duyệt kiểm tra 100 % trước khi đồng bộ | Tự động duyệt không qua người |
| Google Sheets làm hệ thống đích | Tích hợp ERP (SAP, MISA, Odoo) |
| Quy tắc chuẩn hóa cho MYR (`60.30`) và VND (`185.000đ`) | Kiểm tra tính hợp lệ thuế, kế toán |

Hỗ trợ tiếng Việt hiện có ở **mức chuẩn hóa và quy trình** (định dạng số, từ khóa, giao diện). Muốn **khẳng định độ chính xác tiếng Việt** cần một bộ dữ liệu tiếng Việt có nhãn riêng, ví dụ MC-OCR, với thỏa thuận sử dụng hợp lệ. Xem [Mục 3.3](#33-dữ-liệu-tiếng-việt-mc-ocr).

---

## 3. Dữ liệu và trích dẫn

### 3.1 Bộ dữ liệu chính: ICDAR2019-SROIE

| Thuộc tính | Giá trị |
|---|---|
| Nguồn sử dụng | Bản Hugging Face [`jsdnrs/ICDAR2019-SROIE`](https://huggingface.co/datasets/jsdnrs/ICDAR2019-SROIE) |
| Giấy phép (theo dataset card) | **CC BY 4.0** |
| Quy mô | 987 biên lai scan: 626 `train` + 361 `test` |
| Trường mỗi mẫu | `image`, `key`, `image_size`, `entities{company, date, address, total}`, `words[]`, `bboxes[]` |
| Ngôn ngữ / tiền tệ | Tiếng Anh (Malaysia) / MYR |
| Đã xác minh trên máy | Có. Đã tải và kiểm định đủ 987 ảnh và nhãn ngày 30/11/2026 (xem [Mục 4.1](#41-đã-đo-dữ-liệu-và-chất-lượng-dữ-liệu)). |

**Ánh xạ trường**

| SROIE `entities` | Trường ReceiptFlow | Chuẩn hóa áp dụng |
|---|---|---|
| `company` | `seller` | Gộp khoảng trắng; viết thường khi chấm exact match |
| `address` | `seller_address` | Gộp khoảng trắng |
| `date` | `timestamp` | Chuyển sang ISO-8601 (`12-01-19` → `2019-01-12`, `25 DEC 2018` → `2018-12-25`) |
| `total` | `total_cost` | Chuyển sang `Decimal` chính xác (`"60.30"` → `Decimal("60.30")`), tiền tệ `MYR` |

Hai cột `words` và `bboxes` được giữ lại dưới tên `oracle_ocr_lines`. Chúng phục vụ **Pipeline D**, giúp tách lỗi của LLM khỏi lỗi của OCR (xem [Mục 6](#6-các-pipeline-trích-xuất-ai)).

**Vui lòng trích dẫn cuộc thi gốc khi dùng kết quả:**

```bibtex
@inproceedings{huang2019icdar,
  title     = {ICDAR2019 Competition on Scanned Receipt OCR and Information Extraction},
  author    = {Huang, Zheng and Chen, Kai and He, Jianhua and Bai, Xiang and
               Karatzas, Dimosthenis and Lu, Shijian and Jawahar, C. V.},
  booktitle = {2019 International Conference on Document Analysis and Recognition (ICDAR)},
  pages     = {1516--1520},
  year      = {2019}
}
```

### 3.2 Cách chia dữ liệu (không rò rỉ)

Lệnh nạp dữ liệu (`receiptflow import-sroie`) tạo một manifest JSONL có kiểm soát:

- **`test` (361)** là tập test gốc của ICDAR 2019 và bị **khóa**: mọi lệnh benchmark sẽ từ chối tập này nếu không có `--unlock-final-test`. Không dùng nó để chỉnh prompt hay chọn mô hình.
- **`train` (626)** được chia thành **`dev`** và **`val`** theo **nhóm cửa hàng**. Các chi nhánh cùng chuỗi (ví dụ mọi `MR D.I.Y. ... SDN BHD`) có chung `group_id` và luôn nằm cùng một tập. Việc chia dựa trên hàm băm của nhóm nên luôn tái lập được.
- `DataQualityAuditor` từ chối manifest nếu một `group_id` xuất hiện ở nhiều tập, nếu ID bị trùng, hoặc mã SHA-256 sai định dạng.

### 3.3 Dữ liệu tiếng Việt: MC-OCR

[MC-OCR 2021](https://www.rivf2021-mc-ocr.vietnlp.com/dataset) (biên lai tiếng Việt chụp bằng điện thoại, cùng 4 trường) là bộ benchmark tiếng Việt dự kiến. Bộ này **chưa được đưa vào**:

- Trang chính thức yêu cầu đăng ký và ký thỏa thuận sử dụng.
- Các bản trên Hugging Face kiểm tra ngày 30/11/2026 hoặc chỉ có nhãn CSV (không có ảnh), hoặc chỉ có ảnh đã cắt theo từng ô chữ, hoặc báo lỗi schema. File validation của một bản cộng đồng chứa nhãn giả (`"abc abc abc"`).

File `data/manifests/mc_ocr_manifest.jsonl` trong repo là **dữ liệu giả lập gồm 6 bản ghi** với mã SHA-256 giả. Nó chỉ dùng để kiểm thử các định dạng tiếng Việt. **Đây không phải dữ liệu MC-OCR và không được dùng để báo cáo kết quả.**

Nếu có được MC-OCR một cách hợp lệ, hãy trích dẫn:

> Vu, X.-S., Bui, Q.-A., Nguyen, N.-V., Nguyen, T. T. H., & Vu, T. (2021). *MC-OCR Challenge: Mobile-Captured Image Document Recognition for Vietnamese Receipts.* RIVF 2021.

### 3.4 Những gì được đưa lên Git

| Đường dẫn | Có commit? | Nội dung |
|---|---|---|
| `data/manifests/sroie_manifest.jsonl` | Có | 20 bản ghi nhãn SROIE (chỉ văn bản, CC BY 4.0, đã ghi nguồn ở trên) |
| `data/manifests/golden_eval_cases.json` | Có | 4 ca kiểm thử hồi quy viết tay (2 kiểu SROIE, 2 tiếng Việt) |
| `data/manifests/mc_ocr_manifest.jsonl` | Có | Dữ liệu giả lập (xem 3.3) |
| `data/raw/` (ảnh) | **Không** (git-ignore) | Tải lại bằng `import-sroie` |
| `data/processed/` (manifest đủ 987) | **Không** (git-ignore) | Tạo lại bằng `import-sroie` |

---

## 4. Benchmark: đã đo gì, chưa đo gì

### 4.1 Đã đo: dữ liệu và chất lượng dữ liệu

Lệnh: `uv run receiptflow dataops-audit --manifest data/processed/sroie_full_987_manifest.jsonl` (30/11/2026)

| Chỉ số | Giá trị |
|---|---|
| Tổng số bản ghi | **987** |
| `dev` / `val` / `test` | **488 / 138 / 361** |
| Nguồn | `icdar2019_sroie`: 987 |
| Rò rỉ nhóm cửa hàng giữa các tập | **0** |
| Mẫu bị chặn gửi API ngoài | 0 (CC BY 4.0 cho phép) |
| SHA-256 của manifest | `c1841f5a1ab6e4c1da3a9c487677dea5a4ef92cbfca1af3f6c90d78e8525511c` |

### 4.2 Đã đo: cổng hồi quy golden slice (kiểm tra logic, không phải mô hình)

Lệnh: `uv run receiptflow mlops-gate`

> [!NOTE]
> Cổng này đưa **các dự đoán viết sẵn** trong `golden_eval_cases.json` qua đúng bộ chuẩn hóa, kiểm tra chéo và chấm điểm thật.
> Nó chứng minh **logic đánh giá đúng** (đọc số thập phân, đọc ngày, trả `null` khi không đọc được, CER). Nó **không nói gì về độ chính xác của bất kỳ mô hình OCR hay LLM nào.**

| Kiểm tra | Kết quả |
|---|---|
| Số ca | 4 (MYR `60.30`, ngày năm 2 chữ số, VND `185.000đ`, tổng tiền không đọc được phải trả `null`) |
| CER / exact match tên người bán | 0.0 / 1.0 |
| Exact match ngày | 1.0 |
| Exact match tổng tiền | 1.0 |
| Kết luận | `PROMOTE` (đạt 4/4 trụ cột ML Test Score) |

### 4.3 Chưa chạy: độ chính xác, độ trễ và chi phí của mô hình

Bộ đánh giá đã sẵn sàng. Kết quả sẽ được điền sau khi chạy với API key thật trên tập `val`, và chạy một lần trên tập `test` đã khóa cho báo cáo cuối.

| Pipeline | CER người bán ↓ | EM người bán ↑ | EM ngày ↑ | EM tổng tiền ↑ | EM toàn biên lai ↑ | % lỗi ↓ | P50 ms | P95 ms | USD / 100 biên lai |
|---|---|---|---|---|---|---|---|---|---|
| A · PaddleOCR-VL → LLM | *chưa chạy* | *chưa chạy* | *chưa chạy* | *chưa chạy* | *chưa chạy* | *chưa chạy* | *chưa chạy* | *chưa chạy* | *chưa chạy* |
| B · VLM đọc trực tiếp | *chưa chạy* | *chưa chạy* | *chưa chạy* | *chưa chạy* | *chưa chạy* | *chưa chạy* | *chưa chạy* | *chưa chạy* | *chưa chạy* |
| C · Unlimited-OCR → LLM | *chưa chạy* | *chưa chạy* | *chưa chạy* | *chưa chạy* | *chưa chạy* | *chưa chạy* | *chưa chạy* | *chưa chạy* | *chưa chạy* |
| D · Oracle OCR → LLM (ablation) | *chưa chạy* | *chưa chạy* | *chưa chạy* | *chưa chạy* | *chưa chạy* | *chưa chạy* | *chưa chạy* | *chưa chạy* | *chưa chạy* |

**Cách tái lập** (sau khi điền key vào `.env`):

```powershell
uv run receiptflow benchmark --pipeline A_paddle_vl_llm --split val --manifest data/processed/sroie_full_987_manifest.jsonl
uv run receiptflow benchmark --pipeline D_oracle_ocr_llm --split val --manifest data/processed/sroie_full_987_manifest.jsonl
# chỉ cho báo cáo cuối, sau khi đã chốt cấu hình:
uv run receiptflow benchmark --pipeline A_paddle_vl_llm --split test --unlock-final-test --manifest data/processed/sroie_full_987_manifest.jsonl
```

Khi báo cáo, luôn ghi rõ: tên và phiên bản mô hình, `prompt_sha256`, `config_sha256`, SHA-256 của manifest, tập dữ liệu, số mẫu, giới hạn kích thước ảnh và mức đồng thời. Khi mẫu nhỏ, hãy báo cáo khoảng tin cậy; cổng MLOps đã tính sẵn khoảng tin cậy bootstrap 95 % cho độ chính xác tổng tiền.

**Định nghĩa chỉ số**

| Chỉ số | Định nghĩa |
|---|---|
| CER | Khoảng cách Levenshtein ÷ độ dài chuỗi tham chiếu, sau `strip().lower()`, tối đa 1.0 |
| Exact match theo trường | Dự đoán đã chuẩn hóa bằng tham chiếu đã chuẩn hóa. Nếu tham chiếu không có hoặc không đọc được, đáp án đúng duy nhất là `null`. |
| Exact match tổng tiền | So sánh `Decimal` chính xác sau chuẩn hóa. Sai một chữ số là sai. |
| Exact match toàn biên lai | Người bán, ngày và tổng tiền cùng đúng trên một biên lai |
| Tỷ lệ lỗi | Tỷ lệ biên lai không nhận được kết quả có cấu trúc hợp lệ |
| P50 / P95 | Phân vị độ trễ đầu-cuối của pipeline, tính trên mỗi biên lai |

> Chỉ số chính thức của SROIE Task 3 là F1 trên 4 trường. Các số ở trên dùng quy tắc chuẩn hóa riêng của ReceiptFlow, nên **không so sánh trực tiếp được** với bảng xếp hạng ICDAR 2019.

---

## 5. Kiến trúc hệ thống

**Hồ sơ hệ thống**: modular monolith kèm worker chạy nền, xây theo Hexagonal Architecture (Ports and Adapters). Không có microservice, không Redis, không message broker. PostgreSQL đảm nhận cùng lúc vai trò cơ sở dữ liệu, hàng đợi job và outbox.

```mermaid
flowchart LR
    subgraph Users["Người dùng"]
        SUB["Người nộp"]
        REV["Người duyệt"]
    end
    subgraph App["ReceiptFlow AI (một codebase)"]
        UI["Web UI"]
        API["FastAPI"]
        WRK["Worker chạy nền"]
        CLI["CLI benchmark / DataOps"]
        CORE["Application + Domain"]
        DB[("PostgreSQL hoặc SQLite<br/>hồ sơ, job, outbox")]
        FS[("Kho ảnh biên lai")]
    end
    subgraph Cloud["Cloud AI APIs"]
        OCR["PaddleOCR-VL / Unlimited-OCR"]
        LLM["LLM / VLM (JSON schema chặt)"]
    end
    subgraph Auto["Tự động hóa"]
        N8N["n8n"]
        GS["Google Sheets"]
    end
    SUB --> UI --> API --> CORE
    REV --> UI
    WRK --> CORE
    CLI --> CORE
    CORE --> DB
    CORE --> FS
    CORE --> OCR
    CORE --> LLM
    CORE -->|"webhook có ký"| N8N
    N8N --> GS
    N8N -->|"callback có ký"| API
```

**Quy tắc phân tầng** (kiểm tra tự động bằng test AST `tests/unit/test_architecture_invariants.py`):

| Tầng | Đường dẫn | Được import |
|---|---|---|
| Domain | `src/receiptflow/domain/` | Chỉ thư viện chuẩn Python |
| Ports | `src/receiptflow/ports/` | `domain` |
| Application | `src/receiptflow/application/` | `domain`, `ports` |
| Adapters | `src/receiptflow/adapters/` | `domain`, `ports`, thư viện hạ tầng |
| Composition root | `src/receiptflow/bootstrap.py` | Mọi thứ (nơi duy nhất lắp ráp adapter) |

Cùng test này cũng làm build thất bại nếu có `print()`, file dài quá 300 dòng, tên file chung chung (`utils.py`, `helpers.py`), hoặc docstring đầu file mô tả nhiều hơn một trách nhiệm.

**Các quyết định thiết kế chính** được ghi thành ADR trong [`docs/decisions/`](./docs/decisions/):

| ADR | Quyết định |
|---|---|
| [0001](./docs/decisions/0001-hexagonal-modular-monolith.md) | Hexagonal modular monolith. Chưa dùng microservice hay LangGraph. |
| [0002](./docs/decisions/0002-cloud-api-inference-and-spatial-prompting.md) | Suy luận 100 % qua Cloud API (không cần GPU), prompt theo dòng không gian `[Lxx]`, JSON schema chặt |
| [0003](./docs/decisions/0003-postgresql-queue-and-transactional-outbox.md) | Hàng đợi job PostgreSQL `SKIP LOCKED` và transactional outbox sang n8n |
| [0004](./docs/decisions/0004-dataset-governance-and-external-api-gate.md) | SROIE làm benchmark chính, chia theo nhóm cửa hàng, cổng kiểm soát giấy phép gửi API ngoài |

Thiết kế HLD/LLD đầy đủ: [`docs/architecture/PROJECT_DESIGN.md`](./docs/architecture/PROJECT_DESIGN.md).

---

## 6. Các pipeline trích xuất AI

Mọi pipeline đều triển khai chung một port, `ExtractionPipelinePort`. Đổi pipeline chỉ cần sửa cấu hình, không sửa code.

| Mã | Luồng | Mục đích |
|---|---|---|
| `A_paddle_vl_llm` | Cloud PaddleOCR-VL → văn bản `[Lxx]` → Cloud LLM (JSON chặt) | Ứng viên dự kiến cho bản chạy chính |
| `B_direct_vlm` | Ảnh biên lai → Cloud VLM (JSON chặt) | Baseline: có cần tách bước OCR không? |
| `C_unlimited_ocr_llm` | Cloud Unlimited-OCR → `[Lxx]` → Cloud LLM | So sánh với mô hình OCR thứ hai của Baidu |
| `D_oracle_ocr_llm` | Chữ và tọa độ chuẩn của SROIE → `[Lxx]` → Cloud LLM | **Ablation**: loại bỏ lỗi OCR, phần lỗi còn lại thuộc về LLM |

So sánh A với D cho biết bao nhiêu lỗi đến từ OCR, bao nhiêu đến từ việc LLM chọn nhầm dòng.

### 6.1 Kỹ thuật đã áp dụng và nguồn gốc

| Kỹ thuật | Ý tưởng tham khảo từ | Vị trí |
|---|---|---|
| **Dựng lại dòng không gian `[L01]…[Lnn]`**: gom các ô OCR cùng hàng theo thứ tự trái sang phải, khoảng trắng tỉ lệ với khoảng cách thật | Prompt có nhận biết bố cục (LATIN-Prompt; Microsoft DocLLM) | `domain/spatial_layout.py` |
| **Bằng chứng theo mã dòng**: LLM trả `total_cost_line_ids: ["L05"]` thay vì chép lại văn bản. Backend đổi mã dòng thành tọa độ để tô sáng trên giao diện duyệt. | Giảm số token đầu ra, gắn kết quả với nguồn | `domain/value_objects.py::build_evidence_map` |
| **JSON schema chặt** (`response_format: json_schema, strict: true`, `temperature 0`) | Constrained decoding (XGrammar, SGLang) mà nhà cung cấp Cloud hỗ trợ | `adapters/outbound/ai_cloud/cloud_llm_vlm_adapters.py` |
| **Cô lập dữ liệu không đáng tin**: văn bản OCR nằm trong thẻ `<untrusted_receipt_ocr>`, prompt yêu cầu bỏ qua mọi câu lệnh bên trong | Chống prompt injection | `prompts/extract_spatial_ocr_v1.txt` |
| **Tắt nhánh không cần** trong PaddleOCR-VL (`useChartRecognition=false`, `useFormulaRecognition=false`) | Thiết kế coarse-to-fine của PaddleOCR-VL | `configs/pipelines.toml` |
| **Giới hạn số điểm ảnh**: thu ảnh về cạnh dài 1600 px, giữ tỉ lệ, trước khi gửi | Chi phí vision token tăng theo độ phân giải (FastVLM, VLM độ phân giải động) | `adapters/outbound/storage/local_receipt_storage.py`, `max_pixels` trong cấu hình |
| **Kiểm tra chéo số học**: `tạm tính − giảm giá + thuế == tổng`; bỏ qua dòng tiền khách đưa và tiền thừa | Kiểm tra nghiệp vụ | `domain/verification.py` |

> Các kỹ thuật này **đã được cài đặt**. Mỗi kỹ thuật có thực sự cải thiện độ chính xác hay độ trễ không thì **chưa được đo**. Việc đó cần các lượt ablation ở [Mục 4.3](#43-chưa-chạy-độ-chính-xác-độ-trễ-và-chi-phí-của-mô-hình).

### 6.2 Chuẩn hóa tiền tệ (dùng `Decimal` chính xác, không dùng `float`)

| Đầu vào | Đầu ra | Quy tắc |
|---|---|---|
| `60.30`, `RM 9.00`, `1,250.80` | `60.30`, `9.00`, `1250.80` (MYR) | Hai chữ số xu sau dấu `.` |
| `185.000đ`, `1,250,500 VND` | `185000`, `1250500` (VND) | Nhóm ba chữ số hàng nghìn |
| `320.500,00 VNĐ` | `320500` | Hàng nghìn kiểu Việt kèm phần xu bằng 0 |
| `185k`, `185 nghìn` | `185000` | Hậu tố viết tắt lấy từ `configs/normalization_rules.toml` |
| `185.00Ođ` | `185000` | Chữ `O` OCR đọc nhầm cạnh chữ số được sửa thành `0` |
| `[MỜ KHÔNG ĐỌC ĐƯỢC]` | `null` | Không bao giờ đoán số |

---

## 7. Quy trình nghiệp vụ và mô hình dữ liệu

### 7.1 Vòng đời hồ sơ

```mermaid
stateDiagram-v2
    [*] --> SUBMITTED: nộp v1
    SUBMITTED --> EXTRACTING: worker nhận job
    EXTRACTING --> READY_FOR_REVIEW: OCR + LLM thành công
    EXTRACTING --> READY_FOR_REVIEW: hết lượt thử lại (chuyển nhập tay)
    READY_FOR_REVIEW --> APPROVED: người duyệt chấp thuận
    READY_FOR_REVIEW --> CHANGES_REQUESTED: yêu cầu chụp lại
    CHANGES_REQUESTED --> SUBMITTED: người nộp tải v(n+1)
    APPROVED --> [*]
```

`processing_status` và `sync_status` (`NOT_APPLICABLE`, `PENDING_SYNC`, `SYNCED`, `SYNC_FAILED`) là **hai trường riêng**. Một hồ sơ có thể vẫn `APPROVED` trong khi đồng bộ Google Sheets đang `SYNC_FAILED`. Quyết định duyệt không bao giờ bị mất.

### 7.2 Thực thể (ngôn ngữ chung)

| Thực thể | Bảng | Ý nghĩa |
|---|---|---|
| `ExpenseCase` | `expense_case` | Một hồ sơ chi tiêu của một người nộp |
| `SubmissionVersion` | `submission_version` | Một lần tải ảnh; `UNIQUE(expense_case_id, version_number)` |
| `ExtractionRun` | `extraction_run` | Một lượt chạy AI, lưu `pipeline_code`, phiên bản mô hình, `prompt_sha256`, `config_sha256`, độ trễ, chi phí, cờ rủi ro |
| `ReviewDecision` | `review_decision` | Giá trị cuối của người duyệt, danh sách trường đã sửa, nội dung yêu cầu bổ sung |
| `Job` | `job` | Việc chạy nền, có thời hạn khóa (`locked_until`) và bộ đếm lượt thử |
| `OutboxEvent` | `outbox_event` | Sự kiện gửi n8n, ghi **trong cùng giao dịch** với quyết định duyệt; `UNIQUE(idempotency_key)` |
| `SyncRecord` | `sync_record` | Kết quả đồng bộ Google Sheets, upsert theo `idempotency_key` |

Vai trò: `SUBMITTER` chỉ xem và nộp lại hồ sơ của chính mình. Chỉ `REVIEWER` được chấp thuận hoặc yêu cầu bổ sung.

DDL: [`configs/sql/postgres_schema.sql`](./configs/sql/postgres_schema.sql) và [`configs/sql/sqlite_schema.sql`](./configs/sql/sqlite_schema.sql).

### 7.3 Các tình huống đã xử lý

| Tình huống | Cách xử lý |
|---|---|
| Ảnh hỏng hoặc sai định dạng | Kiểm tra magic bytes; trả `400` khi tải lên |
| File quá lớn | Trả `400` (giới hạn `max_upload_bytes`, mặc định 10 MB) |
| Tải lại đúng ảnh cũ | Trùng SHA-256 thì gắn `DUPLICATE_IMAGE`; người duyệt thấy cảnh báo |
| Không đọc được tổng tiền | Để trống `null`; gắn cờ `MISSING_TOTAL_COST` |
| Có nhiều con số tổng tiền | Gắn cờ `AMBIGUOUS_AMOUNT`, kèm danh sách các số ứng viên |
| Cloud API timeout, `429` hoặc `5xx` | Thử lại có giới hạn và jitter, tôn trọng `Retry-After`; quá `max_job_attempts` thì mở chế độ nhập tay |
| Worker bị sập giữa chừng | Hết hạn khóa, worker khác nhận lại job |
| n8n hoặc Sheets bị lỗi | Outbox thử lại có backoff; hồ sơ vẫn `APPROVED` |
| Sheets đã ghi nhưng mất phản hồi | Lần thử lại gọi n8n `appendOrUpdate` theo `expense_case_id`, nên không tạo dòng trùng |

---

## 8. Cấu trúc thư mục

```text
auto-ocr/
├── configs/                      # toàn bộ tham số chạy (không hardcode trong src/)
│   ├── app.toml                  # server, bảo mật, database, lưu trữ, worker, đường dẫn
│   ├── pipelines.toml            # pipeline A/B/C/D, endpoint, timeout, đơn giá
│   ├── ops.toml                  # ngưỡng DataOps, cổng MLOps, chính sách SLO
│   ├── normalization_rules.toml  # ký hiệu tiền tệ, từ khóa tổng tiền/tạm tính/tiền mặt
│   ├── environments/             # dev.toml, staging.toml, production.toml
│   ├── sql/                      # DDL PostgreSQL và SQLite
│   └── n8n/                      # 2 workflow n8n dạng JSON để import
├── prompts/                      # mẫu prompt LLM/VLM và câu phản hồi
├── data/manifests/               # manifest có kiểm soát (ảnh bị git-ignore)
├── docker/                       # docker-compose.{dev,staging,prod}.yml
├── docs/
│   ├── architecture/PROJECT_DESIGN.md
│   ├── decisions/                # ADR 0001–0004
│   ├── runbooks/                 # xử lý sự cố (API ngừng, lỗi đồng bộ, lộ key)
│   └── quality/CHANGE_REVIEW.md  # checklist review PR
├── src/receiptflow/
│   ├── domain/                   # thực thể, máy trạng thái, chuẩn hóa, chỉ số, các engine Ops
│   ├── ports/                    # hợp đồng Protocol (driving và driven)
│   ├── application/              # use case: nộp, trích xuất, duyệt, đồng bộ, benchmark
│   ├── adapters/
│   │   ├── inbound/              # FastAPI router, worker chạy nền
│   │   ├── outbound/             # Postgres, SQLite, Cloud AI, lưu trữ, nạp HF, n8n
│   │   └── security/             # xác thực bearer và HMAC, giới hạn tần suất
│   ├── config/                   # bộ nạp cấu hình duy nhất và schema Pydantic
│   ├── bootstrap.py              # composition root
│   ├── operations.py             # luồng DataOps / MLOps / benchmark
│   └── cli.py                    # lệnh `receiptflow`
├── tests/{unit,integration}/     # 34 test, gồm cả test kiểm tra kiến trúc bằng AST
├── web/                          # giao diện người nộp và người duyệt (HTML/JS/CSS)
├── Dockerfile                    # multi-stage, chạy không root, dùng uv
└── pyproject.toml / uv.lock      # dependency, chỉ quản lý bằng uv
```

---

## 9. Chạy nhanh (local, không Docker, không GPU)

**Yêu cầu**: Windows, macOS hoặc Linux; [`uv`](https://docs.astral.sh/uv/) ≥ 0.12; có Internet. `uv` tự cài Python 3.12 theo `.python-version`.

```powershell
# 1. Cài đúng các dependency đã khóa
uv sync --locked

# 2. Tạo file môi trường local (không bao giờ commit)
Copy-Item .env.example .env        # macOS/Linux: cp .env.example .env

# 3. Tải ICDAR2019-SROIE từ Hugging Face (đủ 987 biên lai, ảnh khoảng 500 MB)
uv run receiptflow import-sroie --train-limit 626 --test-limit 361 --output data/processed/sroie_full_987_manifest.jsonl

# 4. Kiểm tra chất lượng dữ liệu và logic đánh giá
uv run receiptflow dataops-audit --manifest data/processed/sroie_full_987_manifest.jsonl
uv run receiptflow mlops-gate

# 5. Chạy API + worker + giao diện web trong một tiến trình (SQLite, chế độ dev)
uv run receiptflow serve --role unified --port 8000
```

Mở <http://localhost:8000>. Ở môi trường `dev` có sẵn hai token demo, đổi qua lại bằng menu trên giao diện:

| Token | Vai trò |
|---|---|
| `dev-submitter-token` | `SUBMITTER` |
| `dev-reviewer-token` | `REVIEWER` |

> Khi chưa có API key, luồng tải ảnh vẫn chạy, nhưng bước trích xuất sẽ thất bại sau các lượt thử lại và hồ sơ chuyển sang **chế độ nhập tay**. Đây là cơ chế dự phòng có chủ đích.

---

## 10. Cấu hình và môi trường

Cấu hình được nạp **một lần** khi khởi động, theo thứ tự (lớp sau ghi đè lớp trước):

1. `configs/*.toml` (gốc)
2. `configs/environments/<APP_ENV>.toml` (ghi đè theo môi trường)
3. Biến môi trường / `.env`

Kết quả được Pydantic kiểm tra. **Tiến trình từ chối khởi động** nếu cấu hình sai hoặc thiếu. Ví dụ, `staging` và `production` bắt buộc có `DATABASE_URL` và `N8N_WEBHOOK_SECRET`.

| | `dev` | `staging` | `production` |
|---|---|---|---|
| Database | SQLite | PostgreSQL 16 (pool 2–10) | PostgreSQL 16 (pool 4–20) |
| Giới hạn tần suất | tắt | 30 lượt nộp/phút, 60 lượt duyệt/phút | 20 lượt nộp/phút, 50 lượt duyệt/phút |
| Bắt buộc HMAC n8n | không | có | có |
| Token demo | có | không | không |
| Mức log | DEBUG | INFO | INFO |
| Worker | chạy chung tiến trình (`unified`) | container riêng | container riêng, hệ thống file chỉ đọc |

**Biến môi trường**

| Biến | Bắt buộc | Công dụng |
|---|---|---|
| `APP_ENV` | | `dev` (mặc định), `staging`, `production` |
| `SERVICE_ROLE` | | `unified`, `api`, `worker` |
| `HOST`, `PORT`, `LOG_LEVEL` | | Ghi đè cấu hình server |
| `DB_BACKEND`, `DATABASE_URL` | staging/prod | `postgres` + `postgresql://user:pass@host:5432/db` |
| `API_AUTH_TOKENS_JSON` | staging/prod | `{"<token>": {"user_id": "...", "role": "SUBMITTER"\|"REVIEWER"}}` |
| `N8N_WEBHOOK_SECRET` | staging/prod | Khóa bí mật HMAC-SHA256, dùng chung với n8n |
| `N8N_APPROVED_SYNC_WEBHOOK_URL`, `N8N_CHANGE_REQUEST_WEBHOOK_URL` | | URL webhook của n8n |
| `ACTIVE_PIPELINE` | | Ghi đè `active_pipeline` (`A_paddle_vl_llm`, `B_direct_vlm`, `C_unlimited_ocr_llm`) |
| `PADDLE_OCR_VL_API_KEY`, `PADDLE_OCR_VL_ENDPOINT_URL` | Pipeline A | Cloud PaddleOCR-VL |
| `UNLIMITED_OCR_API_KEY`, `UNLIMITED_OCR_ENDPOINT_URL` | Pipeline C | Cloud Unlimited-OCR |
| `LLM_API_KEY`, `LLM_ENDPOINT_URL`, `LLM_MODEL` | A, C, D | Endpoint chat completions tương thích OpenAI |
| `VLM_API_KEY`, `VLM_ENDPOINT_URL`, `VLM_MODEL` | B | Endpoint đa phương thức tương thích OpenAI |

Mỗi `ExtractionRun` lưu `config_sha256` và `prompt_sha256`, nên mọi kết quả đều truy được về đúng cấu hình và prompt đã sinh ra nó.

---

## 11. Tham chiếu CLI

```text
receiptflow serve          [--role unified|api|worker] [--host H] [--port P]
receiptflow worker         [--once]
receiptflow import-sroie   [--train-limit N] [--test-limit N] [--output PATH]
receiptflow dataops-audit  [--manifest PATH]
receiptflow mlops-gate
receiptflow benchmark      --pipeline A_paddle_vl_llm|B_direct_vlm|C_unlimited_ocr_llm|D_oracle_ocr_llm
                           [--split dev|val|test|workflow] [--manifest PATH] [--unlock-final-test]
```

| Lệnh | Công dụng |
|---|---|
| `serve` | Khởi động FastAPI. Với `--role unified`, worker chạy kèm trong một luồng nền. |
| `worker` | Chỉ chạy vòng lặp job và outbox. `--once` xử lý một lượt rồi thoát. |
| `import-sroie` | Tải SROIE qua HTTPS (không cần thư viện thêm), 12 luồng song song, bỏ qua file đã có; ghi manifest và kiểm định ngay. |
| `dataops-audit` | Kiểm tra schema manifest, ID duy nhất, định dạng SHA-256, tách biệt giữa các tập, cờ giấy phép |
| `mlops-gate` | Chạy golden slice hồi quy; trả mã lỗi khác 0 nếu kết luận `BLOCK` |
| `benchmark` | Chạy một pipeline trên một tập; in ra chỉ số dạng JSON. Tập `test` bị từ chối nếu thiếu `--unlock-final-test`. |

---

## 12. Tham chiếu HTTP API

Tài liệu tương tác: <http://localhost:8000/docs> (OpenAPI do FastAPI sinh).

Mọi route `/v1/cases` cần header `Authorization: Bearer <token>`. Mọi phản hồi có `X-Request-ID` để truy vết.

| Phương thức & đường dẫn | Vai trò | Mô tả | Thành công | Lỗi |
|---|---|---|---|---|
| `POST /v1/cases` (multipart: `file`, `purpose`, `description`) | SUBMITTER | Tạo hồ sơ và xếp hàng trích xuất | `202` | `400`, `401`, `429` |
| `GET /v1/cases?processing_status=&limit=` | mọi vai trò | Danh sách hồ sơ (người nộp chỉ thấy của mình) | `200` | `401` |
| `GET /v1/cases/{id}` | chủ hồ sơ hoặc REVIEWER | Chi tiết đầy đủ: phiên bản, lượt chạy AI, quyết định, đồng bộ | `200` | `403`, `404` |
| `GET /v1/cases/{id}/versions/{n}/image` | chủ hồ sơ hoặc REVIEWER | Ảnh biên lai đã lưu | `200` | `403`, `404` |
| `POST /v1/cases/{id}/versions` (multipart: `file`) | chủ hồ sơ | Nộp phiên bản n+1 (chỉ khi `CHANGES_REQUESTED`) | `202` | `403`, `409` |
| `POST /v1/cases/{id}/reviews` (JSON) | REVIEWER | `APPROVE` hoặc `REQUEST_CHANGES` | `200` | `400`, `403`, `409` |
| `POST /v1/webhooks/n8n/sync-callback` | n8n (HMAC) | Báo kết quả đồng bộ Sheets | `200` | `401` |
| `GET /health`, `GET /ready` | không cần | Kiểm tra sống và sẵn sàng | `200` | |
| `GET /metrics` | không cần | Chỉ số dạng Prometheus | `200` | |
| `GET /ops/diagnostics` | không cần | Tốc độ tiêu hao SLO kèm gợi ý nguyên nhân tự động | `200` | |

Ví dụ body khi duyệt:

```json
{
  "submission_version_id": "…",
  "decision_type": "APPROVE",
  "seller": "INDAH GIFT & HOME DECO",
  "timestamp": "2018-10-19",
  "total_cost": "60.30",
  "currency": "MYR"
}
```

Lỗi luôn có một định dạng: `{"error_code": "FORBIDDEN", "detail": "…", "correlation_id": "…"}`.

---

## 13. Tích hợp n8n và Google Sheets

Hai workflow có sẵn trong [`configs/n8n/`](./configs/n8n/). Trong n8n chọn **Workflows → Import from file**.

| File | Kích hoạt | Các bước |
|---|---|---|
| `workflow_1_change_request_notification.json` | `POST /webhook/receiptflow-request-changes` | Xác thực HMAC → soạn thông báo cho người nộp → trả `executionId` |
| `workflow_2_google_sheets_idempotent_sync.json` | `POST /webhook/receiptflow-sync` | Xác thực HMAC → Google Sheets **thêm hoặc cập nhật, khớp theo `expense_case_id`** → ký callback → `POST /v1/webhooks/n8n/sync-callback` |

**Thiết lập**

1. Đặt các biến môi trường cho n8n: `N8N_WEBHOOK_SECRET` (cùng giá trị với backend), `GOOGLE_SHEETS_DOCUMENT_ID`, `RECEIPTFLOW_API_BASE_URL` (ví dụ `http://api:8000`).
2. Tạo credential Google Sheets trong n8n và gắn vào node Sheets.
3. Tạo sheet tên `Expenses` với các cột tiêu đề: `expense_case_id, case_code, approved_version, submitter_user_id, purpose, seller, seller_address, timestamp, total_cost, currency, idempotency_key, decided_at`.
4. Bật cả hai workflow. Nếu n8n chạy ở máy khác, trỏ `N8N_*_WEBHOOK_URL` về máy đó.

**Quy ước chữ ký**: body là JSON gọn có khóa sắp xếp (`separators=(",", ":")`, UTF-8, không escape ký tự non-ASCII). Header `X-ReceiptFlow-Signature: sha256=<hex HMAC của đúng chuỗi byte body>`. Header `Idempotency-Key` mang giá trị `sheets_sync:<expense_case_id>:v<version>`.

> Hai file workflow đã được kiểm tra cấu trúc bằng contract test, nhưng **chưa chạy thật với n8n và Google Sheet thật**. Hãy chạy thử một lượt đầu-cuối trước khi demo.

---

## 14. Triển khai Docker: dev, staging, production

```powershell
# dev: app unified + PostgreSQL 16 + n8n
docker compose -f docker/docker-compose.dev.yml up --build

# staging: tách container api và worker, PostgreSQL, n8n; cần khai báo secret trong shell hoặc file env
docker compose -f docker/docker-compose.staging.yml up -d --build

# production: hệ thống file chỉ đọc, giới hạn CPU và RAM, tách api và worker
docker compose -f docker/docker-compose.prod.yml up -d
```

| Thuộc tính image | Giá trị |
|---|---|
| Nền | `python:3.12-slim`, multi-stage |
| Cài dependency | `uv sync --frozen --no-dev` (tái lập từ `uv.lock`) |
| Người dùng | `appuser` không phải root (uid 10001) |
| Healthcheck | `GET /health` (bỏ qua với vai trò `worker`) |
| Loại khỏi image | `.env*`, khóa, test, tài liệu, dữ liệu thô, các file quy tắc local |

File compose production dùng `${VAR:?message}`, nên thiếu secret là dừng khởi động kèm thông báo rõ ràng.

> Các file Docker đã được viết và kiểm tra cú pháp, nhưng **chưa chạy trên máy phát triển vì máy chưa cài Docker**. CI sẽ build image và chạy các cổng DataOps, MLOps bên trong image.

---

## 15. DataOps, MLOps và AIOps

| Mảng | Cơ chế | Vị trí |
|---|---|---|
| **DataOps** | Manifest ghi nguồn gốc (`dataset_source`, `sha256`, `allow_external_api`, `allow_demo_display`); chia tập theo nhóm cửa hàng; khóa tập test; cổng giấy phép gửi API ngoài | `domain/data_quality_auditor.py`, `receiptflow dataops-audit` |
| **MLOps** | Prompt và cấu hình có phiên bản (SHA-256 lưu trên mỗi lượt chạy); golden slice hồi quy; cổng thăng cấp với ngưỡng trong `configs/ops.toml`; khoảng tin cậy bootstrap 95 %; các trụ cột Google ML Test Score | `domain/mlops_gate.py`, `receiptflow mlops-gate` |
| **AIOps / SRE** | Độ trễ theo từng chặng (`ocr_ms`, `llm_ms`, `total_ms`); cảnh báo SLO đa cửa sổ, đa tốc độ tiêu hao (Google SRE Workbook); **tín hiệu trôi dạt = tỷ lệ lượt duyệt mà người duyệt phải sửa trường**; tự khoanh vùng lỗi (OCR, LLM hay đồng bộ Sheets) kèm gợi ý runbook | `domain/telemetry_aggregator.py`, `domain/incident_diagnostician.py`, `/metrics`, `/ops/diagnostics` |
| **Khả năng phục hồi** | Timeout cho từng lệnh gọi; thử lại có giới hạn và jitter; tôn trọng `Retry-After`; khóa job có thời hạn; hàng đợi dead-letter; chế độ nhập tay dự phòng; transactional outbox | `adapters/outbound/ai_cloud/http_retry_client.py`, `application/process_extraction.py` |

Ngưỡng thăng cấp MLOps (`configs/ops.toml`):

| Chỉ số | Ngưỡng |
|---|---|
| CER tên người bán | ≤ 0.18 |
| Exact match tên người bán | ≥ 0.80 |
| Exact match ngày | ≥ 0.85 |
| Exact match tổng tiền | ≥ 0.90 |
| Exact match toàn biên lai | ≥ 0.75 |
| Tỷ lệ lỗi | ≤ 0.05 |
| P95 trích xuất | ≤ 15 000 ms |

Đây là **mục tiêu thiết kế** đặt ra trước khi chạy mô hình. Cần xem lại sau lần benchmark thật đầu tiên.

Xử lý sự cố: [`docs/runbooks/EXTERNAL_API_AND_SYNC_FAILURE.md`](./docs/runbooks/EXTERNAL_API_AND_SYNC_FAILURE.md).

---

## 16. Kiểm thử và cổng chất lượng

```powershell
uv lock --check
uv run ruff check .
uv run ruff format --check .
uv run mypy src                                   # chế độ strict
uv run receiptflow dataops-audit
uv run receiptflow mlops-gate
uv run pytest --cov=receiptflow --cov-fail-under=85
```

**Kết quả gần nhất trên máy local (30/11/2026, Python 3.12.13, Windows):**

| Cổng | Kết quả |
|---|---|
| Lockfile | đạt (37 package) |
| Ruff lint và format | đạt |
| Mypy strict | đạt (64 file nguồn, 0 lỗi) |
| Pytest | **33 đạt, 1 bỏ qua** |
| Coverage | **85.65 %** (domain ≥ 84 %, ports 100 %, application ≥ 89 %) |

Test bị bỏ qua là contract test PostgreSQL `SKIP LOCKED`. Nó chỉ chạy khi có `TEST_POSTGRES_URL`, điều mà CI cung cấp qua service `postgres:16-alpine`. Test này **chưa chạy trên máy local**.

| Nhóm test | File |
|---|---|
| Kiểm tra kiến trúc (AST) | `tests/unit/test_architecture_invariants.py` |
| Domain, chuẩn hóa, các engine Ops | `tests/unit/test_domain_core_and_normalization.py`, `test_ops_and_evaluation_domain.py` |
| Use case với fake in-memory | `tests/unit/test_application_use_cases.py`, `test_failure_branches_and_rate_limit.py` |
| Nạp cấu hình 3 môi trường | `tests/unit/test_config_loader.py` |
| Contract n8n và vệ sinh Git | `tests/unit/test_n8n_workflows_and_git_hygiene.py` |
| SQLite, lưu trữ, Cloud AI (HTTP giả lập), ký n8n | `tests/integration/*` |
| HTTP đầu-cuối: xác thực, quyền sở hữu (IDOR), duyệt, callback HMAC, metrics | `tests/integration/test_http_api_worker_and_ops.py` |
| Nạp SROIE và Pipeline D | `tests/integration/test_sroie_importer_and_oracle_ablation.py` |

Hook pre-commit tùy chọn (chặn secret và các file quy tắc local, chạy Ruff và Mypy):

```powershell
uvx pre-commit install
```

---

## 17. CI/CD

| Workflow | Kích hoạt | Các job |
|---|---|---|
| [`.github/workflows/ci.yml`](./.github/workflows/ci.yml) | push lên `main`/`staging`/`develop`, PR | uv sync → kiểm tra lockfile → Ruff → Mypy → kiểm định DataOps → cổng MLOps → pytest với service PostgreSQL (coverage ≥ 80 %) → build Docker → chạy các cổng bên trong image |
| [`.github/workflows/cd-promote.yml`](./.github/workflows/cd-promote.yml) | push lên `main`, chạy tay | Cổng chất lượng → build và đẩy image gắn tag commit SHA lên GHCR → kiểm tra môi trường **staging** → kiểm tra môi trường **production** |

Workflow CD thăng cấp **cùng một image bất biến** từ staging sang production. Nó chưa triển khai lên máy chủ thật: hãy nối với nền tảng của bạn (VM, Cloud Run, ECS, v.v.) và thêm quy tắc bảo vệ môi trường trên GitHub.

---

## 18. Bảo mật và xử lý dữ liệu

- **Secret** chỉ nằm trong `.env` hoặc kho secret của nền tảng. `.env`, `.env.*` (trừ `.env.example`), `*.pem`, `*.key`, `*credentials*.json` đều bị git-ignore và bị loại khỏi Docker image.
- **Xác thực**: bearer token tĩnh ánh xạ sang `user_id` và vai trò (bản MVP). **Phân quyền** được kiểm tra phía server cho từng đối tượng: người nộp không đọc được hồ sơ của người khác (`403`).
- **Webhook**: HMAC-SHA256, so sánh thời gian hằng (`hmac.compare_digest`).
- **Tải ảnh lên**: kiểm tra loại file bằng magic bytes, giới hạn dung lượng, sửa hướng ảnh theo EXIF, mã hóa lại thành JPEG, chống path traversal trên khóa lưu trữ.
- **An toàn LLM**: văn bản biên lai là dữ liệu không đáng tin; đầu ra phải khớp schema chặt và được backend kiểm tra lại. Không bao giờ thực thi đầu ra của LLM.
- **Cổng giấy phép dữ liệu**: benchmark dừng ngay nếu có mẫu mang `allow_external_api = false`.
- **Giới hạn tần suất** trên endpoint nộp và duyệt ở staging và production.

---

## 19. Hạn chế đã biết và việc còn mở

| # | Hạng mục | Trạng thái |
|---|---|---|
| 1 | Độ chính xác, độ trễ, chi phí của pipeline A–D | **Chưa chạy**: cần API key |
| 2 | Độ chính xác trên tiếng Việt | **Chưa đo**: cần MC-OCR có giấy phép hoặc mẫu tiếng Việt được đồng ý sử dụng |
| 3 | Định dạng request/response của Cloud PaddleOCR-VL và Unlimited-OCR | Adapter theo định dạng layout-parsing và định dạng tương thích OpenAI đã công bố; **cần đối chiếu với nhà cung cấp thật** trước khi benchmark |
| 4 | `max_pixels` trong `image_url` của Pipeline B | Không phải trường chuẩn OpenAI; một số nhà cung cấp có thể bỏ qua hoặc từ chối |
| 5 | Workflow n8n với Google Sheets thật | Đã test cấu trúc; **chưa chạy đầu-cuối** |
| 6 | Các stack Docker Compose | Chưa chạy local (máy chưa cài Docker); được build trong CI |
| 7 | Adapter PostgreSQL | Contract test chỉ chạy trong CI |
| 8 | Xác thực | Token tĩnh; cần thay bằng OIDC/SSO khi có người dùng thật |
| 9 | Bộ giới hạn tần suất | Lưu trong bộ nhớ, riêng từng tiến trình; cần kho dùng chung nếu chạy nhiều bản API |
| 10 | Kho ảnh biên lai | Ổ đĩa local; cần chuyển sang object storage khi chạy nhiều máy |
| 11 | Phát hiện ảnh gần giống | dHash đã được tính và lưu, nhưng hiện chỉ trùng SHA-256 tuyệt đối mới sinh cảnh báo |

---

## 20. Lộ trình

1. **Spike benchmark**: chạy pipeline A, B, D (và C nếu có) trên `val`; điền bảng ở Mục 4.3; chọn pipeline cho demo dựa trên số liệu.
2. **Phân tích lỗi** theo từng trường và theo chất lượng ảnh; đo tác dụng của từng kỹ thuật ở Mục 6.1 (ablation).
3. **Đánh giá tiếng Việt** với dữ liệu MC-OCR có giấy phép hợp lệ, báo cáo thành bảng riêng.
4. **Demo tự động hóa thật**: n8n + Google Sheets đầu-cuối, kèm thử tình huống mất mạng ngay sau khi Sheets đã ghi.
5. **Báo cáo cuối**: chạy một lần trên tập `test` đã khóa; độ trễ P50/P95 và chi phí cho 100 biên lai; thử nghiệm nhỏ với người dùng nếu được (ghi rõ số người và điều kiện thử).

---

## 21. Tài liệu tham khảo

**Dữ liệu**

- Huang, Z. et al. (2019). *ICDAR2019 Competition on Scanned Receipt OCR and Information Extraction.* ICDAR 2019, tr. 1516–1520. Bản Hugging Face: `jsdnrs/ICDAR2019-SROIE` (CC BY 4.0).
- Vu, X.-S. et al. (2021). *MC-OCR Challenge: Mobile-Captured Image Document Recognition for Vietnamese Receipts.* RIVF 2021. (Dự kiến; chưa đưa vào.)

**Phương pháp tham khảo khi thiết kế**

- Baidu PaddlePaddle Team. Báo cáo kỹ thuật và tài liệu *PaddleOCR-VL*, <https://www.paddleocr.ai>.
- Wang, D. et al. (2024). *DocLLM: A Layout-Aware Generative Language Model for Multimodal Document Understanding.* ACL 2024.
- Wang, W. et al. (2023). *Layout and Task Aware Instruction Prompt for Zero-shot Document Image Question Answering* (LATIN-Prompt).
- Dong, Y. et al. (2024). *XGrammar: Flexible and Efficient Structured Generation Engine for Large Language Models.* arXiv:2411.15100.
- Zheng, L. et al. (2024). *SGLang: Efficient Execution of Structured Language Model Programs.* NeurIPS 2024.
- Vasu, P. K. A. et al. (2025). *FastVLM: Efficient Vision Encoding for Vision Language Models.* CVPR 2025.
- Breck, E. et al. (2017). *The ML Test Score: A Rubric for ML Production Readiness and Technical Debt Reduction.* IEEE Big Data 2017.
- Beyer, B. et al. (2018). *The Site Reliability Workbook*, chương "Alerting on SLOs". O'Reilly / Google.

---

## 22. Giấy phép và ghi nguồn

- **Mã nguồn**: chưa có file giấy phép. Hãy chọn một giấy phép (ví dụ MIT hoặc Apache-2.0) trước khi công khai.
- **Dữ liệu ICDAR2019-SROIE**: CC BY 4.0 theo dataset card trên Hugging Face. Hãy ghi nguồn tác giả gốc (Mục 3.1) mỗi khi phân phối lại dữ liệu hoặc công bố kết quả. Ảnh không được lưu trong repo này.
- Đầu ra của mô hình và API tuân theo điều khoản của nhà cung cấp Cloud bạn dùng.
