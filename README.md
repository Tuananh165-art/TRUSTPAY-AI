# TrustPay AI — Secure Agentic Fintech Workspace

**Your AI team. Your money. Your rules.**

TrustPay AI là workspace tiếng Việt cho mua sắm, tài chính cá nhân, công việc và bán hàng. Người dùng có thể yêu cầu tìm hàng, kiểm tra ngân sách, chuẩn bị đề xuất thanh toán và lên bản nháp công việc trong một cuộc trò chuyện. Hệ thống điều phối các trợ lý, hiển thị nguồn của kết quả và đưa đề xuất qua màn hình phê duyệt của người dùng.

Dự án giải quyết ba khoảng trống khi dùng AI cho tác vụ liên quan đến tiền. Thông tin sản phẩm và sổ chi tiêu nằm ở nhiều nơi. Câu trả lời do AI sinh có thể sai giá, phí hoặc điều khoản. Khi một trợ lý đề xuất giao dịch, người dùng cần biết chính xác điều khoản nào đã được duyệt, lý do giao dịch bị chặn và giao dịch đã đối soát hay chưa.

Workspace này chứa M1/M2 và điểm nối `GuardianClient`. Chế độ demo dùng dữ liệu tổng hợp, Guardian mock và checkout mô phỏng. Guardian M3 độc lập, AP2, SePay Sandbox và IBM AML cần môi trường riêng. [Trạng thái và bằng chứng](STATUS.md)

## Chạy nhanh trên Windows

### Docker Compose

Mở Docker Desktop ở chế độ Linux containers và dùng PowerShell.

~~~powershell
cd "F:\TRUSTPAY AI"
if (-not (Test-Path -LiteralPath .env)) { Copy-Item -LiteralPath .env.example -Destination .env }
$env:COMPOSE_AI_PROVIDER_MODE = "mock"
$env:PAYMENT_MODE = "mock"
$env:ENABLE_TAVILY_SEARCH = "false"
docker compose config --quiet
docker compose up --build -d
docker compose ps
~~~

1. Mở `http://localhost:3000/login` và chọn **Minh Anh · Cá nhân (Tenant A)** → **Vào Workspace**.
2. AI lắng nghe tại `http://localhost:8001/api/v1/readyz`. Sales A2A lắng nghe tại `http://localhost:8002/healthz`. Web, AI, Sales và Redis khởi động từ một lệnh Compose.
3. Khi sửa source, chạy lại `docker compose up --build -d`. Dùng `docker compose logs --tail=100 web ai sales-a2a` để tìm lỗi khởi động. Dùng `docker compose down` để dừng stack.
4. Để chỉ build image Compose, dùng `docker compose build`. Nếu cổng 3000, 8001, 8002 hoặc Redis 6379 đã có tiến trình khác, kiểm tra tiến trình đang sở hữu cổng trước khi khởi động.

Compose đọc `.env` ở thư mục gốc. Biến PowerShell ở trên cố định chế độ mock cho buổi demo. Khi muốn dùng cấu hình provider riêng, mở PowerShell mới hoặc gỡ các override đó. Storage trong Compose là memory. Khởi động lại AI sẽ làm mất dữ liệu ghi trong phiên demo và nạp lại fixture. Readiness có thể báo `configured_unverified` đối với provider đã khai báo. [Cấu hình môi trường](docs/engineering/ENV_SETUP.md)

### Chạy không cần Docker

Yêu cầu Node.js **22.14.0**, pnpm **10.11.0** qua Corepack, Python **3.12** và uv. Launcher quản lý ba tiến trình cục bộ, kiểm tra cổng trước khi mở và dùng `services/ai/.venv`. Dùng PowerShell với thư mục gốc của repo.

~~~powershell
cd "F:\TRUSTPAY AI"
.\scripts\trustpay.ps1 setup

$env:APP_ENV = "development"
$env:AI_PROVIDER_MODE = "mock"
$env:PAYMENT_MODE = "mock"
$env:ENABLE_LIVE_PAYMENTS = "false"
$env:STORAGE_BACKEND = "memory"
$env:ENABLE_TAVILY_SEARCH = "false"
$env:LANGSMITH_TRACING = "false"
npm.cmd run dev
~~~

Mở `http://127.0.0.1:3000/login`. Dùng `npm.cmd run dev:stop` để dừng các tiến trình do launcher tạo. Nếu đã chạy Compose trên cùng các cổng thì dùng stack Compose hoặc dừng nó trước khi chạy launcher.

Để build Web và sinh kiểu dữ liệu route Next.js sau một checkout mới, chạy các lệnh sau với môi trường Node của repo.

~~~powershell
pnpm --filter @trustpay/web typecheck
pnpm --filter @trustpay/web build
~~~

Script `typecheck` chạy `next typegen` trước `tsc`. Nếu editor vẫn báo lỗi ở `tsconfig.json` nhưng CLI đã qua, chọn **TypeScript: Select TypeScript Version → Use Workspace Version** trong VS Code rồi khởi động lại TypeScript server. [Tài liệu TypeScript của Next.js](https://nextjs.org/docs/app/api-reference/cli/next)

## Demo trong 4 phút

Dán prompt sau trong Workspace của Minh Anh.

> Tìm bàn phím cơ dưới 1,5 triệu, kiểm tra ngân sách tháng này, lập đề xuất thanh toán cho KB-MECH-01 nếu hợp lệ và tạo bản nháp nhắc kiểm tra bảo hành bàn phím ngày mai lúc 09:00. Tôi sẽ tự xác nhận điều khoản và lịch nhắc.

1. Mở **Tiến trình 5 Trợ lý & Kiểm định (SSE)**. Đối chiếu các agent tham gia, thẻ báo giá và **Nguồn trích dẫn & Chứng cứ**. Fixture mới có `KB-MECH-01` tổng **1.230.000 VND**, ngân sách khả dụng **2.300.000 VND** và trần giao dịch **1.500.000 VND**.
2. Mở **Payment Review** trên proposal. Xác nhận điều khoản khi bộ đếm cổng còn **0**. Sau **Mở checkout (Mock)**, xem `CHECKOUT_PENDING` và **1 lượt gọi**. **Sự kiện PAID** chỉ dùng để mô phỏng đối soát.
3. Thử `KB-PRO-02` có tổng **1.510.000 VND**, đọc `PER_TX_CAP_EXCEEDED` và xem sự kiện trong **Guardian Audit**. Quay lại Workspace, kiểm tra giờ của công việc rồi xác nhận bản nháp nếu đồng ý.

Có kịch bản trình chiếu theo thời lượng 4, 8 và 12–15 phút, kèm thoại, prompt và các cảnh RAG, Jev, Voice/OCR/VietQR. [Kịch bản hackathon](docs/demo/HACKATHON_DEMO_SCRIPT.md) · [Hướng dẫn kiểm thử UI](docs/testing/UI_FUNCTIONAL_TEST_GUIDE.md)

## Tính năng

| Thành phần | Giá trị với người dùng |
|---|---|
| Shopping Agent | Tra catalog, lấy báo giá từ Sales A2A hoặc nguồn nội bộ, hiển thị tồn kho, phí, tổng VND, hiệu lực và nguồn. |
| Finance Agent | Đọc sổ, tính số khả dụng từ ngân sách, chi tiêu và khoản đang giữ. Có trạng thái riêng cho tài khoản chưa có sổ. |
| Personal Agent | Chuẩn bị bản nháp công việc theo giờ Việt Nam và cho người dùng xác nhận. Lịch nhắc là bản ghi riêng. |
| Sales Agent | Đọc tồn kho và chính sách, hỗ trợ xem trước phản hồi, để chủ shop rà soát và xác nhận đơn nháp theo quyền. |
| Payment Agent | Chuẩn bị đề xuất có điều khoản và bằng chứng. Người dùng xem trên Payment Review, Guardian xét policy, checkout và kết quả đối soát. |
| Agentic RAG và Evaluation | Truy xuất theo quyền, ghép tìm kiếm dense với tìm kiếm từ khóa tiếng Việt, xếp hạng lại và trả citation. Evaluator kiểm tra số tiền, trạng thái và bằng chứng trước khi đánh giá chất lượng. |
| Phiên, quyền và bộ nhớ | Persona demo, luồng đăng nhập email/mật khẩu qua Supabase, cô lập tenant, audit. Người dùng có thể đồng ý lưu hoặc xóa sở thích, ví dụ `preferred_sku` của Shopping. |
| Voice, OCR và VietQR | Nhận dạng mic trong trình duyệt, endpoint STT upload, đọc hóa đơn, kiểm CRC và cảnh báo lệch dữ liệu VietQR. Người dùng rà soát trường trích xuất trước khi dùng bản xem trước. |

Tính năng AI cốt lõi là **biến một yêu cầu tiếng Việt thành kế hoạch có thể kiểm tra và có điểm dừng**. Người dùng thấy agent nào đã làm việc, thông tin dựa vào nguồn nào, số tiền đến từ dữ liệu nào và bước nào đang chờ họ. Nếu thiếu nguồn, RAG hoặc Evaluator có thể báo thiếu bằng chứng. Nếu một báo giá hợp lý về mặt sản phẩm nhưng vượt policy, đề xuất có thể bị chặn và audit ghi lý do.

## Kiến trúc và workflow

~~~mermaid
flowchart LR
  U["Người dùng"] --> W["Next.js Workspace và BFF"]
  W --> A["FastAPI + LangGraph Orchestrator"]
  A --> D["Shopping, Finance, Personal, Sales, Payment"]
  A --> R["RAG theo tenant + Evaluator"]
  D --> S["Sales peer qua A2A"]
  R --> K["Memory hoặc PostgreSQL + pgvector"]
  R --> C["Redis hoặc Upstash"]
  R -. "Tra cứu công khai nếu thiếu nguồn" .-> T["Tavily"]
  D --> P["Gateway đề xuất GuardianClient"]
  W --> B["Payment Review và Guardian Audit"]
  B --> P
  P --> G["Mock Guardian hoặc Guardian M3"]
~~~

1. Web gửi chat qua BFF cùng origin. FastAPI xác thực danh tính, tenant và role, rồi tạo run. UI nhận sự kiện SSE theo thứ tự và có thể đọc snapshot của run.
2. LangGraph định tuyến yêu cầu, chạy các bước đọc phù hợp và làm rõ thông tin khi cần. Sales có peer A2A riêng. LangGraph giữ checkpoint riêng cho mỗi run, kể cả khi các run dùng chung thread.
3. RAG lọc quyền và phiên bản tài liệu, ghép kết quả dense và FTS, dùng RRF và rerank. Bộ nhớ sở thích được dùng theo đồng thuận. Cache có phân vùng và phiên bản. Sổ chi tiêu, quyền và trạng thái thanh toán đọc từ nguồn có thẩm quyền.
4. Giá và hạn mức được so bằng số nguyên VND. Báo giá, ngân sách và đề xuất có thể được trình bày trực tiếp từ kết quả công cụ. Trình kiểm định dùng quy tắc xác định, có judge theo mode và tối đa hai lần sửa. Nếu run còn thiếu bằng chứng, UI giữ trạng thái tương ứng.
5. Guardian kiểm tra đề xuất, phiên bản điều khoản, phạm vi quyền, hạn mức và số khả dụng. Xác nhận người dùng và checkout là hai bước. `PAID` lấy từ trạng thái đối soát của Guardian.

| Đường dẫn | Phần phụ trách |
|---|---|
| `apps/web` | Next.js App Router, UI chat và các màn review, audit, privacy |
| `services/ai` | FastAPI, graph, công cụ, truy xuất, phiên chat, media, Sales A2A và cổng Guardian |
| `packages/contracts` | OpenAPI, JSON Schema, kiểu TypeScript và fixture chia sẻ |
| `supabase` | Migration PostgreSQL trong phạm vi M1/M2, RLS và dữ liệu seed |
| `data` | Corpus, bộ đánh giá và media tổng hợp |
| `scripts`, `.github/workflows` | Launcher, kiểm thử, provider smoke và tự động hóa build/phát hành |

Chi tiết về luồng điều phối và RAG nằm trong [kiến trúc](docs/architecture/ARCHITECTURE.md), [agent workflow](docs/architecture/AGENT_WORKFLOW.md), [RAG design](docs/architecture/RAG_DESIGN.md) và [API](docs/api/API.md).

## Công nghệ, model và provider

| Nhóm | Công nghệ và vai trò |
|---|---|
| Web | Next.js 15, React 19, TypeScript, Tailwind CSS, TanStack Query và Lucide |
| AI/API | Python 3.12, FastAPI, Pydantic, Uvicorn, LangGraph, LangChain Core, SDK A2A |
| Dữ liệu | Supabase Auth/PostgreSQL, pgvector, FTS tiếng Việt, Redis và tùy chọn Upstash REST |
| DeepSeek | Mặc định `deepseek-chat` cho sinh văn bản ở các nhánh dùng LLM. Báo giá và proposal có nguồn dữ liệu nghiệp vụ riêng. |
| Gemini | Mặc định `gemini-2.5-flash` cho định tuyến có cấu trúc và judge. Embedding mặc định `gemini-embedding-001`, cấu hình **768 chiều**. |
| Jev | TypeSafe System One `jev-latest` khi bật opt-in ở chế độ AI real. Có thể thêm đường Shopping khi confidence ≥ 0,85. |
| Tavily và LangSmith | Tavily bổ sung nguồn web công khai khi đạt điều kiện. LangSmith phục vụ trace đã che dữ liệu nhạy cảm và mặc định tắt trong Compose. |
| Media | Nhận dạng giọng nói của trình duyệt, Faster-Whisper `base` cho STT CPU tùy cấu hình, PaddleOCR/OpenCV cho OCR CPU, parser VietQR TLV/CRC-16. |
| Kiểm thử và đóng gói | pytest, Hypothesis, Vitest, Playwright, pnpm, uv, Docker Compose và GitHub Actions |

Tên model là mặc định từ cấu hình hiện tại. Cấu hình hiện diện và provider trả lời thành công là hai mức bằng chứng riêng. Thông tin thư viện và giấy phép phụ thuộc nằm trong [Third-party credits](docs/demo/THIRD_PARTY.md).

### Bật tích hợp có chủ đích

- **DeepSeek, Gemini, Jev và Tavily.** Dùng key trong `.env` riêng. Với Compose, đặt `COMPOSE_AI_PROVIDER_MODE=real`. Jev cần `ENABLE_TYPESAFE_CHAT_ROUTING=true`. Tavily cần `ENABLE_TAVILY_SEARCH=true` và áp dụng bộ lọc dữ liệu công khai. Các cấu hình cục bộ được đọc lại khi container tạo mới.
- **SePay Sandbox và AP2.** Chuyển `PAYMENT_MODE=sandbox` và trỏ `GUARDIAN_INTERNAL_URL` đến Guardian M3 đã cấu hình SePay Sandbox. Guardian xử lý giao dịch và callback. AP2, AML và đối soát cần bằng chứng từ môi trường M3. M1/M2 giữ `ENABLE_LIVE_PAYMENTS=false`.
- **Hosted Web.** Image release có giao diện hosted, yêu cầu URL AI backend có thể truy cập từ Web, cấu hình nhận dạng Supabase và tài khoản có membership. `npm run dev` khởi động local. Xem [ENV_SETUP.md](docs/engineering/ENV_SETUP.md) và [STATUS.md](STATUS.md) trước khi trình diễn môi trường hosted.

## Kiểm thử và CI/CD

### Lệnh cục bộ

~~~powershell
.\scripts\trustpay.ps1 test
.\scripts\trustpay.ps1 test-security
.\scripts\trustpay.ps1 eval
~~~

`test` kiểm tra backend mock, kiểu Web, Vitest và build. Test PostgreSQL/Storage và CPU STT/OCR chạy riêng với fixture hoặc model và phụ thuộc tương ứng. Lệnh `eval` cập nhật báo cáo offline của repo. CI ghi báo cáo vào artifact riêng.

Để chạy Playwright, dùng cùng PowerShell và cùng đường dẫn cache cho lệnh cài lẫn chạy. Đảm bảo stack mock đã sẵn sàng tại cổng 3000, 8001 và 8002.

~~~powershell
$env:PLAYWRIGHT_BROWSERS_PATH = Join-Path (Get-Location) '.cache\ms-playwright'
pnpm --filter @trustpay/web exec playwright install chromium
pnpm --filter @trustpay/web test:e2e
~~~

Nếu đã dùng `TRUSTPAY_CACHE_DIR` hoặc đã cài Chromium ở cache khác, đặt `PLAYWRIGHT_BROWSERS_PATH` về đúng thư mục đã cài. [Runbook](docs/engineering/RUNBOOK.md)

### GitHub Actions

| Workflow | Kích hoạt | Nội dung |
|---|---|---|
| [CI](.github/workflows/ci.yml) | Pull request, push lên `main`, chạy thủ công hoặc được workflow khác gọi | Cài từ lockfile, kiểm tra backend mock và hợp đồng, tạo báo cáo eval, lint/typecheck/Vitest/build Web, xác nhận cấu hình Compose và chạy Playwright trên Web build với AI, Sales A2A và Redis cục bộ. |
| [Container delivery](.github/workflows/delivery.yml) | Chạy thủ công trên nhánh mặc định | Gọi lại CI, build image Web bằng target `release` và image chung cho AI/Sales. Dùng tag `sha-<commit>`. Chọn `publish=true` để đẩy lên GHCR bằng quyền `packages: write` của `GITHUB_TOKEN`. |

Trên GitHub, mở **Actions → Container delivery → Run workflow**. Chọn nhánh mặc định và giữ `publish=false` để chỉ kiểm tra build. Chọn `publish=true` khi muốn xuất bản image. Tên image nằm trong job summary. Image Web chạy `next start`. AI và Sales dùng chung image với lệnh khởi động riêng. Việc chạy image trên môi trường đích cần cấu hình runtime riêng. [Hướng dẫn GHCR của GitHub](https://docs.github.com/en/actions/tutorials/publish-packages/publish-docker-images)

Khi thiết lập ruleset cho nhánh chính, chọn hai check **AI, contracts and offline evaluation** và **Web build and browser smoke** sau lần chạy CI đầu tiên. Tab **Artifacts** giữ báo cáo backend/eval và chẩn đoán browser khi lỗi trong 7 ngày.

CI không cần key AI hay SePay. Job backend bỏ qua nhóm cần PostgreSQL/Storage thật và các test model CPU. Browser CI chạy fixture mock. Dùng [STATUS.md](STATUS.md) để đối chiếu kết quả tại từng môi trường.

## Tài liệu

| Tài liệu | Dùng để |
|---|---|
| [Kịch bản hackathon](docs/demo/HACKATHON_DEMO_SCRIPT.md) và [UI test guide](docs/testing/UI_FUNCTIONAL_TEST_GUIDE.md) | Trình chiếu, prompt và tiêu chí kiểm tra |
| [Cấu hình](docs/engineering/ENV_SETUP.md) và [Runbook](docs/engineering/RUNBOOK.md) | Cài đặt, mode chạy và xử lý sự cố |
| [Mô hình dữ liệu](docs/data/DATA_MODEL.md) và [API](docs/api/API.md) | Contract, schema, ACL và nguồn dữ liệu |
| [Threat model](docs/security/THREAT_MODEL.md) và [Privacy](docs/security/PRIVACY.md) | Ranh giới quyền, dữ liệu và media |
| [Status](STATUS.md), [CHANGELOG](CHANGELOG.md) và [Báo cáo eval](docs/testing/EVAL_REPORT.md) | Kết quả đo đã ghi, phần còn mở và thay đổi |
