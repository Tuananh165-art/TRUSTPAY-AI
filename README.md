# TRUSTPAY AI — Trợ lý Tài chính & Mua sắm Đa Tác Tử An Toàn

<p align="center">
  <img src="docs/assets/logo-team.png" alt="Logo đội TD26-TEFAMP" width="140" />
</p>

**Đội thi:** `TD26-TEFAMP` · **Trưởng nhóm:** Nguyễn Phước Anh Dũng · **MoMo Tech Contest 2026**  
**Khẩu hiệu:** *Your AI team. Your money. Your rules.*

---

## 1. Giới thiệu & Giá trị Cốt lõi

**TRUSTPAY AI** là không gian làm việc tiếng Việt hợp nhất **5 trợ lý chuyên biệt + 1 Bộ kiểm định độc lập** (Shopping, Finance, Personal, Sales A2A, Payment, Evaluator), kết nối tìm kiếm sản phẩm **Web / Google Shopping thời gian thực** qua Tavily AI và lớp bảo vệ giao dịch **Guardian** theo nguyên tắc **Anti-Dark-Pattern**:

- **Tìm sản phẩm trên Web / Google kèm báo giá bảo vệ Guardian:** Tra cứu sản phẩm bất kỳ ra liên kết trang bán hàng trực tuyến + Google Shopping, song song với báo giá xác thực nội bộ / A2A.
- **Số học tiền VND xác định 100% (Integer VND):** Không bao giờ dùng LLM đoán cộng trừ tiền, phí hoặc số dư; `RuntimeEvaluator` tự kiểm tra toàn bộ số liệu và bằng chứng trước khi hiển thị.
- **Giao diện sạch cho người dùng cuối:** Toàn bộ mã băm mật mã (`SHA-256`), phiên bản điều khoản và truy xuất nguồn được gói gọn trong ngăn **"Chi tiết xác thực & kiểm toán"** và màn hình **Guardian Audit** (`/audit`).
- **Tách biệt 2 bước an toàn & Chống giả mạo biên lai:** AI **chỉ tạo Đề xuất thanh toán (`0 lượt gọi cổng thanh toán`)**. Bước 1 *Xác nhận điều khoản* và Bước 2 *Mở cổng checkout* tách biệt hoàn toàn; chỉ sự kiện đối soát từ Guardian mới chuyển trạng thái `PAID`.
- **Đa phương thức & Cô lập Đa Tenant:** Hỗ trợ quét **OCR / VietQR (EMVCo CRC-16)** cảnh báo lệch tên/số tiền, lập **Fintech Transfer Bill**, giọng nói tiếng Việt, và cô lập tuyệt đối Tenant A / Tenant B (HTTP `403`).

---

## 2. Tài khoản Dùng thử Hoạt động (1-Click trên `/login`)

Mở trang đăng nhập `/login` và bấm **Vào Workspace** ở một trong các tài khoản trải nghiệm:

| Tài khoản dùng thử | Vai trò | Kịch bản kiểm thử |
|---|---|---|
| **Minh Anh · Cá nhân (Tenant A)** | Cá nhân (`personal`) | Ngân sách 3.000.000 ₫ · Đã chi 600.000 ₫ · Tạm giữ 100.000 ₫ · **Khả dụng 2.300.000 ₫** · Hạn mức GD: **1.500.000 ₫** |
| **Tài khoản mới · Sổ trống (Tenant A)** | Cá nhân (`personal`) | Kiểm chứng AI từ chối suy đoán số dư khi sổ chi tiêu trống |
| **Shop TechVN · Chủ shop (Tenant A)** | Chủ shop (`merchant`) | Quản lý tồn kho, duyệt đơn nháp 1 lần, xem trước tin nhắn khách |
| **Kiểm duyệt viên · Read-only (Tenant A)** | Kiểm duyệt (`reviewer`) | Chỉ đọc Nhật ký Kiểm toán `/audit` & thu hồi quyền ủy quyền (**Revoke**) |
| **Người dùng Tenant B** | Cá nhân (`personal`) | Kiểm chứng cô lập dữ liệu đa tenant (truy cập chéo Tenant A bị chặn HTTP `403`) |

---

## 3. Hướng dẫn Cài đặt & Chạy sản phẩm

### Yêu cầu môi trường
- **Node.js** `>= 20` (khuyến nghị `22.14.0`) + **pnpm** `10.11.0`
- **Python** `3.12` + **uv** (tự quản lý `.venv` trong `services/ai/.venv`)

### Cách 1: Chạy trực tiếp trên máy (Khuyên dùng cho Demo & TryCloudflare)

~~~powershell
# 1. Thiết lập môi trường & biến cấu hình
Copy-Item .env.example .env -ErrorAction SilentlyContinue
pnpm install
uv sync --project services/ai

# 2. Mở 3 terminal chạy lần lượt 3 dịch vụ:
# Terminal 1 — Sales A2A Peer (:8002)
services\ai\.venv\Scripts\python.exe -m uvicorn app.sales_a2a_server:app --app-dir services/ai --host 127.0.0.1 --port 8002

# Terminal 2 — FastAPI + LangGraph AI Orchestrator (:8001)
services\ai\.venv\Scripts\python.exe -m uvicorn app.main:app --app-dir services/ai --host 127.0.0.1 --port 8001

# Terminal 3 — Next.js Production Web App (:3000)
$env:AI_INTERNAL_URL = "http://127.0.0.1:8001"
pnpm --filter @trustpay/web build
pnpm --filter @trustpay/web start
~~~

Truy cập `http://127.0.0.1:3000/login`.

#### Public URL nhanh bằng Cloudflare Quick Tunnel (`trycloudflare`)
Toàn bộ API từ trình duyệt gọi qua same-origin Next.js BFF (`/api/v1/*`), nên bạn chỉ cần tunnel cổng `3000`:

~~~powershell
cloudflared tunnel --url http://127.0.0.1:3000
~~~

### Cách 2: Docker Compose

~~~powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
docker compose up --build -d
~~~

---

## 4. Kiến trúc Hệ thống

~~~mermaid
flowchart LR
  U["Người dùng / Ban Giám Khảo"] --> W["Next.js 15 App Router + Same-Origin BFF (:3000)"]
  W --> A["FastAPI + LangGraph Orchestrator (:8001)"]
  A --> D["Shopping · Finance · Personal · Sales · Payment"]
  A --> R["Agentic RAG (Dense + FTS + RRF) & RuntimeEvaluator"]
  D --> S["Sales A2A Server (:8002)"]
  R -. "Tìm kiếm sản phẩm Web/Google + PII Firewall" .-> T["Tavily Public Web Search"]
  D --> P["GuardianClient Policy & Audit Gateway"]
  W --> B["Payment Review (/review) & Audit (/audit)"]
  B --> P
~~~

| Thư mục | Vai trò chính |
|---|---|
| `apps/web` | Giao diện Next.js 15, Chat SSE, Shopping Cards (nội bộ + Web/Google), Payment Review 2 bước, Guardian Audit, OCR/VietQR, Transfer Bill, Settings |
| `services/ai` | Backend FastAPI, LangGraph DAG Orchestrator, RuntimeEvaluator, ToolRegistry, Agentic RAG + Tavily PII Firewall, Sales A2A Server, Guardian Proxy |
| `packages/contracts` | JSON Schema Draft 2020-12 & kiểu TypeScript dùng chung giữa Web và AI |
| `supabase` | PostgreSQL + pgvector + RLS migrations và dữ liệu seed |
| `scripts` | Script kiểm thử hợp đồng API & tải (`scripts/testing/`), quay video demo (`scripts/demo/`), đóng gói nộp bài (`scripts/packaging/`) |
| `docs` | Kiến trúc, báo cáo kiểm thử & hiệu năng thực đo, kịch bản demo, nháp Hướng dẫn 1 trang A4 & Outline 10 Slide |

---

## 5. Công nghệ, Tài sản có sẵn, Thư viện Mã nguồn mở & Công cụ AI (Khai báo theo Thể lệ)

### Công nghệ sử dụng
- **Frontend:** Next.js `15.2+` (`15.5.29`), React `19`, TypeScript `5.7`, Tailwind CSS `3.4`, TanStack Query `v5`, Lucide React.
- **Backend & Agent Orchestration:** Python `3.12`, FastAPI, Pydantic v2, Uvicorn, LangGraph, LangChain Core, Google/DeepSeek/Tavily SDKs, A2A SDK (`a2a-sdk==1.3.1`).
- **Lưu trữ & Bộ nhớ đệm:** PostgreSQL / `pgvector`, Upstash Redis REST / Redis, In-memory seeded repository cho chế độ sandbox.
- **Kiểm thử:** `pytest`, `pytest-asyncio`, `hypothesis`, `vitest`, `@testing-library/react`, `playwright`, `httpx` concurrency benchmark.

### Danh sách tài sản có sẵn (Pre-existing Assets)
- Dữ liệu mô phỏng sản phẩm công nghệ & FAQ Markdown trong `data/corpus/` và fixture tổng hợp trong `services/ai/app/storage/memory_repo.py`, `packages/contracts/`.
- Không sử dụng dữ liệu khách hàng thật hoặc thông tin thanh toán thật (`PAYMENT_MODE=mock`, `ENABLE_LIVE_PAYMENTS=false`).
- Logo đội `docs/assets/logo-team.png` (`apps/web/public/logo-team.png`, `apps/web/src/app/icon.png`) được tạo mới phục vụ cuộc thi MoMo Tech Contest 2026.

### Thư viện mã nguồn mở chính (`docs/demo/THIRD_PARTY.md`)
- Backend (MIT / Apache-2.0 / BSD): `fastapi`, `uvicorn`, `pydantic`, `pydantic-settings`, `langgraph`, `langchain-core`, `a2a-sdk`, `httpx`, `redis`, `psycopg`, `pillow`, `pyyaml`, `jsonschema`, `pytest`, `hypothesis`, `imageio-ffmpeg`.
- Frontend (MIT / ISC / Apache-2.0): `next`, `react`, `react-dom`, `@tanstack/react-query`, `lucide-react`, `tailwindcss`, `typescript`, `vitest`, `@testing-library/react`, `@playwright/test`.
- Chi tiết đầy đủ trong [THIRD_PARTY.md](docs/demo/THIRD_PARTY.md).

### Công cụ & Mô hình AI đã sử dụng
- **Mô hình LLM / Embedding trong hệ thống:** `deepseek-chat` (tổng hợp phản hồi tiếng Việt), `gemini-2.5-flash` (định tuyến DAG có cấu trúc & `RuntimeEvaluator` judge), `gemini-embedding-001` / `gemini-embedding-2` (vector embedding cho RAG), **Tavily Search API** (tìm kiếm liên kết sản phẩm Web/Google công khai qua PII Firewall).
- **Công cụ AI hỗ trợ phát triển:** Antigravity Agentic Coding Assistant hỗ trợ thiết kế kiến trúc, tái cấu trúc UI/UX, sinh bộ kiểm thử tự động và tạo asset logo đội `TD26-TEFAMP`.

---

## 6. Kết quả Kiểm thử & Đo hiệu năng Thực tế

Xem báo cáo số liệu chi tiết tại [API_AND_PERFORMANCE_REPORT.md](docs/testing/API_AND_PERFORMANCE_REPORT.md):
- **Backend (`pytest`):** 184 test passed (kịch bản bảo mật đa tenant, Guardian DENY, RAG ACL, Web/Google Search, Contracts).
- **Frontend (`typecheck` + `Vitest` + `next build`):** `tsc --noEmit` 0 lỗi · `9/9` test suites (`36/36` tests) PASS · Production build PASS.
- **API & Tải đồng thời (`scripts/testing/api_and_perf_suite.py`):** 9/9 test hợp đồng & bảo mật PASS · `788.7 req/s` (`healthz` p50 `21.49 ms`), `815.9 req/s` (`finance/summary` p50 `12.92 ms`), `0.0%` lỗi ở tải burst `50` concurrent workers.
