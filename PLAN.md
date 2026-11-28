# TRUSTPAY AI — PLAN.md v2.0

**Ngày lập:** 28/11/2026 · **Múi giờ:** Asia/Ho_Chi_Minh · **Đội:** 3 thành viên  
**Nguồn yêu cầu:** [TRUSTPAY_AI_MASTER_PROMPT_CODEX.md](<F:/TRUSTPAY AI/TRUSTPAY_AI_MASTER_PROMPT_CODEX.md>)  
**Trạng thái:** Bản thay thế đầy đủ cho [PLAN.md](<F:/TRUSTPAY AI/PLAN.md>). Repo hiện ở commit `6e8a748`, working tree sạch, có hai tài liệu và chưa có ứng dụng. Plan Mode giữ bản này trong phản hồi, nên `PLAN.md` trên ổ đĩa vẫn là bản 1.0.

## 1. Clarify sản phẩm, quyết định và phạm vi

### 1.1 Hai phần dùng chung một hành trình

| Phần | Người dùng nhận được gì | Người phụ trách |
|---|---|---|
| **Multi-Agent Workspace và Agentic RAG** | Người dùng nói hoặc nhập tiếng Việt để tìm hàng, đối chiếu ngân sách, xem nguồn, chuẩn bị mua và tạo nhắc lịch. Chủ shop xem tồn kho, chuẩn bị đơn và trả báo giá qua A2A. | **M1** sở hữu nền tảng AI/RAG và tích hợp. **M2** sở hữu trợ lý nghiệp vụ, Sales Agent, media và giao diện. |
| **Idea 1 — AgentPay Guardian** | Trước checkout, người dùng thấy đúng điều khoản cần duyệt. Guardian xác minh quyền, proof, người nhận, số tiền, ngân sách và rủi ro. Sau checkout, người dùng nhận trạng thái đã được đối soát. | **M3** sở hữu approval, AP2/A2A Guardian, policy, provider, đối soát, audit và IBM AML. |

**Hành trình chính.** Người dùng nói: “Tìm bàn phím dưới 1,5 triệu, kiểm tra ngân sách tháng này, mua giúp tôi nếu phù hợp và nhắc tôi ngày giao.” STT tạo transcript có thể sửa. Shopping lấy tối đa ba lựa chọn. Sales trả báo giá có version qua A2A. Finance tính khả năng chi từ ledger fixture. Payment tạo đề xuất. Người dùng đối chiếu và duyệt trên UI. Guardian xác minh và chỉ mở checkout khi đủ điều kiện. Sau khi xác nhận `PAID`, Sales cập nhật đơn và Personal tạo nhắc lịch đã được cho phép.

**Bằng chứng giá trị của Idea 1.** Cùng hành trình đó, nếu báo giá đổi sau khi hiển thị, Guardian yêu cầu duyệt lại. Nếu proof sai, quyền hết hạn hoặc người nhận lệch, Guardian chặn với reason code và số lần mở checkout bằng **0**. Người chấm có thể xem điều khoản, trạng thái và audit trực tiếp trên UI.

### 1.2 Quyết định đã có và câu hỏi cần đóng

| ID | Quyết định hoặc việc cần xác minh | Điều kiện đóng · Owner |
|---|---|---|
| Q01 | Repo greenfield về mã nguồn. Giữ master prompt và thay nội dung `PLAN.md` bằng bản này khi được phép ghi file. | S00 ghi branch, commit, toolchain và baseline · M1 |
| Q02 | Đội đã đăng ký. Sprint **29/11–03/12/2026**. Dùng ước lượng gốc **31h/28h/30h** cho chuyên môn M1/M2/M3, cộng việc chung và host. | S00 xác nhận giờ rảnh thực tế. Hạn chính thức **23:59:59 ngày 03/12 GMT+7** · M1 |
| Q03/Q08 | UI tiếng Việt, một merchant demo, catalog nội bộ, persona cá nhân/chủ shop/reviewer chỉ đọc. Thêm tenant B để kiểm cách ly. | Seed chạy lặp lại, ba vai trò có quyền phù hợp, tenant B không đọc tenant A · M1/M2 |
| Q04 | Checkout mặc định **mock**. Tích hợp đích là **SePay Gateway sandbox**. | Chỉ mở smoke sau khi có merchant test, callback HTTPS được phép, đối chiếu điều kiện phí/quota, và C04 đạt · M3 |
| Q05/Q11 | Xác nhận riêng từng checkout trên trusted UI. Giới hạn lấy từ fixture, VND nguyên, ngân sách tính cả reservation. Media demo giữ tối đa **24h**. | Có test trước/sau approval, hết hạn, revoke và cleanup. Ủy quyền tự động chỉ xét ở P1 với quyết định riêng · M3/M2 |
| Q06 | DeepSeek, Gemini, Tavily và LangSmith là yêu cầu tích hợp. Local dùng fixture khi quyền API chưa sẵn. Trace cloud chỉ nhận fixture đã khử nhạy cảm và được phép. | Ghi quyền, model, quota, region và smoke riêng từng dịch vụ. Thông tin xác thực đi qua môi trường bảo mật · M1 |
| Q07 | STT và OCR chạy CPU local trước. | Chạy audio/ảnh tiếng Việt có số tiền; lưu exact-field match và latency. Nếu model không đạt, ghi ADR cho lựa chọn thay thế được duyệt · M2 |
| Q09 | Tracker **Markdown trong repo**. Giữ ID của master prompt và một nơi cập nhật trạng thái cho mỗi ticket. | S00 thiết lập cấu hình tracker local, glossary/ADR và skill inventory · M1 |
| Q10 | Dùng host HTTPS giới hạn truy cập cho giám khảo, tài khoản demo và dữ liệu tổng hợp. Đối chiếu quyền sử dụng dữ liệu, model, asset và mã tái sử dụng. | H01 cần quyền deploy, account smoke từ mạng ngoài và kế hoạch duy trì đến **11/12/2026** · M1 lead, M2/M3 review |

**P0** gồm năm trợ lý, phối hợp đa miền, A2A SDK giữa các tiến trình, AP2 proof theo revision đã pin, Agentic RAG có ACL và citation, DeepSeek/Gemini/Tavily/LangSmith, voice/OCR, IBM synthetic benchmark và payment sandbox theo các gate bên dưới. Trải nghiệm offline, kiểm tra tích hợp ngoài và dùng thử qua host có báo cáo riêng.

**P1** gồm merchant API ngoài, price watch, lịch OAuth, CRM, TTS/streaming audio, semantic cache cho FAQ public, dự báo và thử nghiệm delegation trong sandbox. Mở P1 sau khi P0 đạt. Phạm vi sản phẩm là checkout demo có người dùng xác nhận, dữ liệu tổng hợp và trạng thái có thể kiểm chứng.

### 1.3 Phương án kiến trúc đã chọn

| Phương án đã cân nhắc | Quyết định và lý do |
|---|---|
| Gộp orchestration và thanh toán vào cùng một API | Chọn **AI modular monolith + Go Guardian riêng**. Hai bên chia sẻ schema nghiệp vụ; Guardian có identity, DB grants, state và provider credentials riêng. Đây là ranh giới cần kiểm bằng contract và E2E. |
| Mỗi trợ lý chạy một service | Chọn bốn trợ lý nghiệp vụ dưới dạng module/subgraph và **Sales Agent riêng** để có đúng một biên cộng tác A2A trong luồng chính. Guardian A2A là biên yêu cầu đánh giá, với quyền khác luồng checkout. |
| Tích hợp ngân hàng trực tiếp hoặc dùng QR như bằng chứng đã trả | Chọn **mock offline + SePay Gateway sandbox**, IPN xác thực và tra cứu trạng thái do server thực hiện. NAPAS247/VietQR dùng đúng vai trò rail/QR tham chiếu. [NAPAS Developer](https://developer.napas.com.vn/vi) · [SePay Gateway sandbox](https://developer.sepay.vn/vi/cong-thanh-toan/sandbox) |
| Hosted trước hoặc local trước | Chọn **local-first, kiểm điều kiện host từ ngày 1**. Local cho feedback loop và demo dự phòng. Hosted smoke là gate riêng vì giám khảo cần tự truy cập. [Đề thi MoMo](https://techday.momo.vn/topic.html) · [Thể lệ](https://techday.momo.vn/assets/docs/the-le-cuoc-thi.pdf) |

## 2. Tech stack, hệ thống và hợp đồng

### 2.1 Stack chốt để build

| Thành phần | Lựa chọn | Bằng chứng tối thiểu |
|---|---|---|
| Web | Next.js App Router, TypeScript, Tailwind, shadcn/ui, TanStack Query, SSE. Node 24 và pnpm qua Corepack, pin package manager sau smoke. | Build từ lockfile; login, stream/reconnect, review checkout và nhận biên nhận qua browser. |
| AI runtime | **Python 3.11**, uv, FastAPI, Pydantic v2. Python 3.12 là ứng viên dự phòng nếu compatibility spike xác nhận. | Freeze `uv.lock`, smoke import và tool call trong container sạch. |
| Tools và orchestration | **LangChain** typed tools, **LangGraph** supervisor/subgraphs, Postgres checkpointer. | Graph chạy multi-intent, có clarify/resume, giữ đúng scope sau khi nối lại. |
| Generation | **DeepSeek API** qua provider adapter, model ID từ config. | Một generation và một tool call thật có schema, timeout và redacted output. [DeepSeek Tool Calls](https://api-docs.deepseek.com/guides/tool_calls/) |
| Decision, judge, embedding | **Gemini API**. Tách config cho route/judge và embedding; pin model/dimension sau smoke. | Structured route, judge trả schema; embedding cùng model/dimension ở cả ingest và query. [Gemini embeddings](https://ai.google.dev/gemini-api/docs/embeddings) |
| Web search | **Tavily Search** là tool LangChain có schema. Tool discovery nội bộ dựa trên capability registry. | Truy vấn public có nguồn, timestamp và giới hạn domain/kích thước; query có dữ liệu private bị chặn. [Tavily Search](https://docs.tavily.com/documentation/api-reference/endpoint/search) |
| Knowledge, auth, storage | **Supabase Auth, Postgres, pgvector, FTS và private Storage**. Redis cache; phép đọc DB theo user/tenant. | Dense + sparse + rerank chạy với DB thật; hai tenant, nguồn mới/cũ và delete/invalidate đạt. [Supabase hybrid search](https://supabase.com/docs/guides/ai/hybrid-search) |
| Quan sát và eval | **LangSmith**, dataset có target rõ, trace remote opt-in sau redaction, local metrics mặc định. | Chạy evaluator và báo cáo có số mẫu. Remote trace chỉ được tính khi có bằng chứng upload đã duyệt. [LangSmith Evaluation](https://docs.langchain.com/langsmith/evaluation-types) |
| Voice và OCR | `MediaRecorder`, ffmpeg, **faster-whisper** multilingual `base` trên CPU, **PaddleOCR** tiếng Việt làm ứng viên, OpenCV/QR decoder. | Mẫu audio và hóa đơn tiếng Việt chạy thật, hiện confidence/provenance và sửa được trường sai. [faster-whisper](https://github.com/SYSTRAN/faster-whisper) · [PaddleOCR](https://www.paddleocr.ai/latest/en/version3.x/pipeline_usage/OCR.html) |
| Guardian | **Go `net/http` + pgx/Postgres**. Pure policy functions, DB transactions, provider interface, worker reconciliation. | Test qua trusted API, mock provider counter, concurrency trên DB thật và audit. |
| Protocol | **A2A spec v1.0.1 / Python SDK v1.1.1** là cặp ứng viên. **AP2 v0.2.0**, commit `b4587ac1d055888a73b4b21750973cffba961793`, là revision tài liệu tham chiếu. | A2A qua hai process có auth; AP2 chạy positive/negative proof theo spec. Ghi compatibility trước khi pin runtime. [A2A spec](https://github.com/a2aproject/A2A/releases/tag/v1.0.1) · [A2A Python SDK](https://github.com/a2aproject/a2a-python/releases/tag/v1.1.1) · [AP2 revision](https://github.com/google-agentic-commerce/AP2/commit/b4587ac1d055888a73b4b21750973cffba961793) |
| Payment và QR | **SePay Gateway sandbox** làm provider đích, `MockPaymentProvider` mặc định. **VietQR** parse/preview với fixture thử nghiệm, **NAPAS247** là rail tham chiếu. | Signed form, IPN và lookup có fixture theo docs. Nghiệm thu tài khoản sandbox thực hiện riêng. Docs xác nhận có sandbox; phí/quota và quyền merchant cần xác nhận theo tài khoản. [SePay sandbox](https://developer.sepay.vn/vi/cong-thanh-toan/sandbox) · [Bảng giá SePay](https://sepay.vn/bang-gia.html) · [NAPAS/VietQR](https://en.napas.com.vn/napas-fastfund-247-with-vietqr-code-service) |
| Risk data | **IBM AMLSim** mẫu tái lập; **IBM AML-Data** subset là nguồn thay thế khi phù hợp quyền truy cập và license. pandas và scikit-learn baseline. | Dataset manifest, temporal split, report có dữ liệu IBM thực sự được import. [AMLSim](https://github.com/IBM/AMLSim) · [IBM AML-Data](https://github.com/IBM/AML-Data) |
| Test, delivery | Pytest, Go test, Vitest, Playwright, schema contract tests, Docker Compose, GitHub Actions. Host Linux HTTPS được duyệt. | Fresh clone, test local không cần paid keys, chạy host bằng tài khoản demo và kiểm từ mạng ngoài. |

**Baseline máy phát triển.** Lần kiểm tra trước ghi nhận Node 24.22.1, Corepack 0.36.0, Python 3.11.9/3.12.13, uv 0.11.13, Go 1.26.10, ffmpeg 8.1.1 và Docker Compose CLI. Docker engine chưa phản hồi, `npm.cmd` và Supabase CLI chưa thấy trên PATH khi đó. S00 kiểm lại trên máy build và một máy xác minh độc lập. Đây là điều kiện chạy môi trường, chưa có kết quả build ứng dụng.

### 2.2 Runtime, ranh giới và luồng chính

```mermaid
flowchart LR
    U["Cá nhân / chủ shop / reviewer"] --> W["Next.js · session và trusted UI"]
    W --> AUTH["Supabase Auth"]
    W --> AI["FastAPI · LangGraph"]
    W --> G["Go Guardian · approval và payment"]
    AI --> SA["Sales Agent riêng · A2A"]
    AI --> R["Knowledge · pgvector/FTS · Redis"]
    AI --> L["DeepSeek · Gemini · Tavily"]
    AI --> LS["LangSmith · telemetry đã lọc"]
    AI --> GA["A2A review adapter"]
    GA --> G
    G --> AP["AP2 verifier"]
    G --> DB["Postgres · payment, reservation, audit"]
    G --> P["Mock / SePay sandbox"]
    P --> G
    DB --> O["Outbox · order / reminder"]
```

```mermaid
sequenceDiagram
    actor U as Người dùng
    participant W as Web
    participant A as Orchestrator
    participant S as Sales A2A
    participant G as Guardian
    participant P as Mock / SePay sandbox

    U->>W: Nói yêu cầu, sửa transcript
    W->>A: Gửi yêu cầu đã xác nhận nội dung
    A->>S: Lấy báo giá có version và nguồn
    S-->>A: Trả quote artifact
    A->>A: Finance tính khả năng chi, validator kiểm facts
    A->>G: Tạo đề xuất với quote/order refs
    G-->>W: Điều khoản bất biến, version/hash, expiry
    U->>W: Xác nhận chính xác đề xuất
    W->>G: Gửi approval có session và idempotency
    G->>G: Xác minh proof, policy, budget và reservation
    alt Cho phép
        G-->>W: Checkout đã được cấp và trạng thái pending
        W->>P: Người dùng mở checkout sandbox
        P-->>G: Thông báo đã xác thực
        G->>P: Tra cứu trạng thái nguồn
        G-->>W: PAID sau commit, rồi receipt và reminder
    else Review, deny hoặc outcome chưa rõ
        G-->>W: Reason code, trạng thái và bước tiếp theo
    end
```

- Browser đi qua HTTPS cùng origin cho chat, proposal, approval và status. Reverse proxy giữ SSE hoạt động qua reconnect. Admin, DB, verifier và service-only APIs nằm trên mạng nội bộ. Chỉ mở webhook khi C05 và quyền callback đã đạt.
- AI và A2A peers có thể đề xuất hoặc cung cấp facts. Backend xác thực tenant, quyền, nguồn, version và số tiền. Chỉ Guardian được giữ reservation, cấp checkout, xử lý IPN và xác nhận payment state.
- Postgres là nguồn chuẩn cho quyền, quote, ledger, budget và payment. Redis chỉ tăng tốc retrieval. Supabase service key, signing keys và provider keys được cấp đúng service, không đi qua model, browser hoặc trace.

### 2.3 Freeze hợp đồng trước khi chia nhánh

| Hợp đồng | Dữ liệu bắt buộc và quy tắc | Owner |
|---|---|---|
| `RequestContext` | `request_id`, `tenant_id`, `user_id`, `session_id`, role, locale. Server lấy từ identity xác thực. | M1 |
| `AgentResult`, `EvidenceRef` | `step_id`, agent, status, facts có unit và evidence IDs, warnings và proposal refs. Evidence có URI, source type, trust class, version, thời điểm và span. | M1; M2 cung cấp fixture nghiệp vụ |
| `QuoteSnapshot` | Merchant, SKU, qty, unit price VND, stock, fee, `quote_version`, `expires_at`, source. `order_id` tham chiếu snapshot. | M2 |
| `PaymentProposal`, `Approval` | `proposal_id`, version, order/quote/merchant, item snapshot, subtotal/fee/total, `VND`, expiry, canonical hash, user/tenant/agent binding. Server tạo hash từ snapshot. Approval ghi expected version/hash, actor, thời gian và phạm vi. | M3 |
| `GuardianDecision` | `DENY`, `REQUIRE_REVIEW` hoặc `ALLOW_TO_INITIATE_CHECKOUT`, reason codes, policy version và evidence refs đã lọc. | M3 |
| `PaymentStatus`, `PaymentEvent` | `payment_id`, canonical state, mode, amount/currency, `updated_at`, receipt ref đã che thông tin. Event có ID và correlation; phát sau commit. | M3; M1/M2 tiêu thụ |

**API freeze.** Dùng OpenAPI và JSON Schema trong `packages/contracts`, fixture hợp lệ/không hợp lệ chạy ở Python, Go và TypeScript. Giữ nhóm `/api/v1` từ master prompt:

- **M1:** chat runs, SSE events, status, clarification, knowledge ingest/delete, memory. Thêm `POST /memory` cho preference đồng ý rõ ràng.
- **M2:** media audio/image, catalog, orders, tasks, finance summary. Thêm `POST /orders/{id}/confirm` để xác nhận đúng bản draft một lần.
- **M3:** Guardian proposal, approve/reject, revoke, status, audit, webhook. Evaluate và checkout initiation dùng service identity nội bộ. AP2 wire object và A2A message dùng revision/SDK tương ứng.
- **Quy ước ghi:** `Idempotency-Key`, expected version khi áp dụng, số tiền `VND` nguyên trong miền an toàn cross-language, lỗi `{code,message,request_id,details}` đã lọc. Cùng key/cùng yêu cầu trả kết quả trước đó; cùng key/khác yêu cầu trả conflict. Cơ chế chống ghi trùng dùng thêm khóa nghiệp vụ tại DB, kể cả request khác idempotency key.
- **Quy ước stream:** `run.started`, `agent.started/completed`, `evidence.ready`, `clarification.required`, `proposal.ready`, `approval.required`, `payment.pending/paid/denied`, `run.completed/failed`. Dùng cursor và dedup event ID. Khi stream bị gián đoạn, đọc lại trạng thái từ GET canonical.

**Phân vùng dữ liệu.** M1 quản auth/membership, conversation/checkpoint, run/step, docs/chunks, memory. M2 quản merchant/product/quote, orders/items, tasks/reminders và media. M3 quản budget/ledger, agency/authorization, proposal/approval, risk/policy, payment/reservation, provider events/outbox/audit. Mỗi owner viết migration, constraint, seed và rollback của nhóm bảng. Một người duyệt thứ tự migration tại integration; test RLS hai tenant và grants từng service.

## 3. Workflow cần triển khai

### 3.1 Năm trợ lý và hành vi nhìn thấy trên UI

| Trợ lý | Công cụ P0 | Đầu ra, điều kiện dừng và giới hạn |
|---|---|---|
| **Shopping — M2** | `search_catalog`, `get_product`, `compare_quotes`, `web_search`, `draft_cart` | Tối đa ba lựa chọn, giá gồm phí khi so với budget, có stock/freshness/source. Quote hết hạn cần lấy lại. |
| **Personal — M2** | `list_tasks`, `draft_task`, `create_task`, `list_reminders` | Task preview, xác nhận đúng phiên bản, thời điểm nhất quán `Asia/Ho_Chi_Minh`. Sau `PAID`, tạo nhắc lịch đúng một lần nếu được cho phép và có thời điểm giao. Nếu thiếu ngày giao, hỏi lại. |
| **Payment — M2 + M3** | `list_orders`, `draft_payment`, `request_guardian_review`, `get_payment_status` | Đề xuất, QR/OCR preview, trạng thái và lý do từ Guardian. Checkout cấp qua luồng approval của M3. |
| **Sales — M2** | `search_merchant_kb`, `get_inventory`, `draft_order`, `draft_customer_reply`, A2A `merchant_catalog_quote` | Giá/tồn từ tenant hiện hành, draft có version, xác nhận order qua UI chủ shop; phản hồi khách chỉ ở dạng preview. |
| **Finance — M2 + M3** | `get_ledger_summary`, `get_budget`, `calculate_affordability`, `categorize_expense`, `draft_budget` | Tổng theo tháng, category, timestamp và affordability tính bằng code. Nếu ledger trống, hiển thị thiếu dữ liệu. M3 sở hữu số liệu ledger/budget phía ghi. |

**Kịch bản dữ liệu độc lập cho test.** Fixture minh họa có budget `3.000.000`, đã chi `600.000`, đang reserved `100.000`, còn `2.300.000 VND`; policy mỗi lần `1.500.000 VND`. Quote A `1.200.000 + 30.000` qua giới hạn; quote B `1.450.000 + 60.000` vượt cap. Test dùng expected values cố định. Sau checkout A, số liệu ledger và reservation khớp; khi callback lặp, ledger và reminder vẫn chỉ có một bản ghi mới.

### 3.2 Orchestrator, Agentic RAG và đánh giá

1. **Chuẩn hóa.** Tạo `RequestContext`, resolve media ref theo scope, lấy transcript đã được người dùng sửa. Gắn dữ liệu từ OCR, QR, web, document và peer với nguồn và trust class.
2. **Định tuyến.** Gemini đề xuất intent/slots/DAG. Pydantic kiểm schema, server kiểm cạnh phụ thuộc, tool capability và slot quan trọng. Quy tắc ban đầu là tối đa 5 domain tasks, độ sâu 2, 4 tool calls/agent, 12 toàn run. Thiếu dữ kiện thì checkpoint và gửi `clarification.required`.
3. **Thực hiện.** Chạy nhánh đọc độc lập song song. Shopping lấy quote, Finance kiểm khả năng chi, sau đó Payment mới lập proposal và Personal chỉ soạn reminder. Reducer hợp nhất theo step/evidence ID. Ghi dữ liệu qua trusted action API và idempotency, ngoài node có thể replay.
4. **RAG.** Ingest corpora public/merchant/private có ACL, chuẩn hóa NFC, dedup hash, lưu chunk metadata và publish version nguyên tử. Bắt đầu chunk 350–600 tokens, overlap 50–100, so sánh 256/512/768. Retrieval lấy dense cosine top 20 và FTS `simple` top 20 từ tập tài liệu được phép, RRF, rerank top 8 rồi dùng tối đa 4–6 đoạn làm evidence. So sánh dense/hybrid/rerank trên gold set. Tavily tối đa hai lượt, query public đã lọc. Thiếu nguồn hoặc nguồn mâu thuẫn thì hiển thị bất định hoặc hỏi lại.
5. **Sinh và kiểm kết quả.** DeepSeek diễn đạt hoặc đề xuất theo facts. Validator kiểm citation tồn tại, type, số, trạng thái và wording; Gemini judge đánh relevance/grounding. Tối đa hai lần repair có cùng evidence, không phát sinh side effect. Provider AI lỗi thì render facts an toàn hoặc partial có nhãn `DEGRADED`.
6. **Memory và cache.** Checkpoint theo user/thread phục vụ resume. Preference dài hạn cần consent, có provenance, expiry và xóa được. Redis key gồm tenant, visibility/user scope, locale, corpus/model/prompt/retriever version; TTL khởi đầu retrieval 5 phút, FAQ công khai 15 phút, Tavily 3 phút. Delete làm mới version và dọn index/cache; Redis lỗi đi qua DB với cùng ACL. Payment status, số dư và quyền duyệt đọc từ nguồn chuẩn.
7. **Telemetry.** Ghi request ID, tool, version, latency, token, lỗi và policy result đã lọc. LangSmith trace mặc định tắt upload, local metrics luôn hoạt động. Điều kiện duyệt cloud áp dụng trước khi gửi dữ liệu ra ngoài.

### 3.3 Idea 1 — Approval, proof, rủi ro và thanh toán

| Bước | Quy tắc triển khai | Hành vi khi lỗi |
|---|---|---|
| **1. Proposal** | Guardian lấy quote/order có thẩm quyền, tính lại total, lưu snapshot/version/hash bất biến. UI hiển thị merchant đã che ID, item, fee, total, nguồn, expiry và phạm vi. | Quote cũ hoặc mismatch buộc tạo proposal mới. |
| **2. Approval** | Người dùng bấm xác nhận qua session hợp lệ và CSRF protection. Lưu version/hash, user/tenant/session binding, thời gian và nonce. Thiết kế nút tách bạch giữa `Xác nhận điều khoản` và `Mở checkout`; proof được xử lý sau xác nhận. | Từ chối, hết hạn, hash đổi hoặc revoke dẫn tới reason code rõ ràng. |
| **3. AP2 và A2A** | Dùng closed Checkout/Payment Mandate theo spec v0.2.0. M3 ghi signer, verifier, trust anchors, encoding và binding. Nếu adapter riêng, response phải xác thực và gắn đúng proof digest/proposal/version. A2A `evaluate_payment_proposal` chỉ yêu cầu đánh giá. | Proof lỗi hoặc verifier unavailable chặn sandbox. Fixture mock riêng ghi rõ proof mô phỏng. |
| **4. Policy và hold budget** | Kiểm proof, nonce/expiry/revoke, tenant/user/agent, merchant, cart/hash/currency, quote version, cap, budget tính cả hold, risk. Dùng Go reason codes và transaction/CAS để giữ chỗ, ghi operation key và outbox. | Hard rule lỗi trả `DENY`. Tín hiệu rủi ro thiếu hoặc bất nhất trả `REQUIRE_REVIEW`; reviewer không có quyền bỏ qua hard rule. |
| **5. Checkout** | Worker claim operation và kiểm quyền lại trước khi cấp/gửi checkout; khóa DB kết thúc trước network I/O. `create_checkout` trả checkout descriptor theo mode. Với SePay, Guardian ký form theo docs và trình duyệt gửi form sau xác nhận. Ghi riêng **số descriptor được cấp** và **số lần gửi provider quan sát được**. | Chặn cấp lại descriptor tùy tiện. Với trạng thái gửi chưa rõ, giữ order ref và lookup trước khi thử lại. C05 kiểm hành vi browser replay/idempotency của provider trước khi coi gate sandbox đạt. |
| **6. Đối soát** | Xác thực IPN theo config provider, tìm đúng order/merchant/env/amount/currency/transaction ref, dedup event và tra cứu REST có xác thực. Hai đường IPN và reconcile dùng cùng transaction transition. | Redirect, QR và screenshot không cập nhật `PAID`. Mismatch đưa review. Timeout mơ hồ ghi `UNKNOWN`, giữ reservation đến khi biết trạng thái. |
| **7. Fulfillment** | Khi xác nhận `PAID`, commit đúng một ledger posting và outbox event. Sales và Personal consume theo khóa nghiệp vụ để cập nhật đơn và reminder đúng một lần. | Retry consumer an toàn. Revoke chặn operation chưa claim; nếu đã gửi checkout, đối soát kết quả trước khi xử lý tiếp. |

**FSM.** `DRAFT → PROPOSED → REVIEW_REQUIRED → APPROVED → AUTHORIZED → CHECKOUT_PENDING`. Từ pending chuyển `PAID`, `FAILED`, `CANCELLED` hoặc `UNKNOWN` theo bằng chứng. `DENIED`/`EXPIRED` kết thúc các nhánh trước gửi tương ứng. `UNKNOWN` chỉ thoát qua đối soát có xác thực. `ALLOW_TO_INITIATE_CHECKOUT` là quyết định mở checkout. `PAID` là trạng thái đã đối soát.

**Spike AP2 cần chạy sớm.** Spec v0.2.0 mô tả Checkout/Payment Mandate, còn sample human-present card cùng tag vẫn dùng `IntentMandate`/`CartMandate`. C01 lưu hai kết quả riêng: sample nguyên bản nếu chạy được và verifier test theo spec đã chọn. C04 yêu cầu fixture dương tính, sai binding, hết hạn và sai trust anchor. Dùng thư viện crypto chuẩn và reviewer độc lập. AP2 là profile tham chiếu nội bộ; SePay được tích hợp qua provider adapter riêng. [AP2 specification](https://github.com/google-agentic-commerce/AP2/blob/v0.2.0/docs/ap2/specification.md) · [AP2 sample](https://github.com/google-agentic-commerce/AP2/tree/v0.2.0/code/samples/python/scenarios/a2a/human-present/cards)

**Gate SePay/VietQR.** Demo mặc định có mock checkout xác thực. Gateway sandbox và SePay Test Mode được kiểm theo profile riêng. Chỉ bật `sepay_sandbox` khi có merchant test, khóa sandbox, quyền callback, proof đạt và verified lookup. Chọn IPN secret authentication, dùng các trường thực có trong docs và fixture. QR chỉ chứa dữ liệu test được phép, hiển thị DEMO và luôn có bước preview. Khóa runtime từ chối cấu hình host/credential production. [SePay Sandbox](https://developer.sepay.vn/vi/cong-thanh-toan/sandbox) · [SePay IPN](https://developer.sepay.vn/vi/cong-thanh-toan/IPN) · [SePay Test Mode](https://docs.sepay.vn/test-mode.html)

**IBM AML.** C06 nhập dữ liệu synthetic của IBM, ghi URL/revision/checksum/license/schema/counts/currency. Chia thời gian theo train/validation/test và kiểm entity overlap. Feature chỉ dùng thông tin trước thời điểm giao dịch. So sánh rule baseline và Logistic Regression có class weights, tune threshold ở validation, báo cáo held-out test, PR-AUC, precision, recall, F1, false positives và latency. Tránh raw dataset trong repo. AML chỉ đưa ra advisory trên tài khoản fixture đã map; thiếu mapping trả `unknown`. [AMLSim](https://github.com/IBM/AMLSim) · [IBM AML-Data licensing](https://github.com/IBM/AML-Data)

### 3.4 Media và giao diện

- **Media:** M2 triển khai record/upload có quyền người dùng, kiểm MIME thực, size/duration/dimensions, chạy parser và ffmpeg trong worker có giới hạn. Hiện transcript hoặc vùng OCR gốc cùng trường merchant/amount/order/date có confidence. QR thiếu hoặc lệch dữ liệu yêu cầu review. Bucket private, URL ngắn hạn, cleanup tối đa 24h.
- **Workspace:** một màn hình chat có năm khả năng và cards theo ngữ cảnh. Citation mở nguồn và hiển thị ngày. Finance/Personal/Sales dùng panel. Payment Review và Guardian Audit có deep link theo phiên đăng nhập.
- **Trạng thái:** loading, empty, error, offline, clarify, stale, deny, pending, unknown, paid. Responsive, keyboard/focus/contrast, nhãn văn bản cùng màu. `MOCK`/`SANDBOX`/`DEGRADED` nhìn thấy từ màn hình chính và biên nhận.

## 4. TODO chi tiết theo ba thành viên

**Cách đọc ticket.** Mỗi mục dưới đây còn mở. Dependencies là điều kiện **đóng** để tích hợp. Có thể chuẩn bị fixture/UI từ trước nếu phần đó không cần kết quả runtime. Khi materialize backlog, mỗi ID có một ticket Markdown và một owner. Spec giữ yêu cầu ổn định, ticket giữ trạng thái, `STATUS.md` ghi checkpoint và blocker.

### 4.1 Việc chung

- [ ] **S00 — Freeze requirement, môi trường và giao diện liên nhóm · 2h/cả đội.** M1 xác minh toolchain/Docker và mở inventory; M2 chuẩn bị kịch bản UX, catalog/ledger/media fixture; M3 viết acceptance về quyền/tiền và kiểm điều kiện AP2/SePay. Cùng chốt fields và fixtures `valid`, `stale`, `denied`, `pending`. Publish schema cho ba ngôn ngữ. **Đóng khi** hai phía AI/Guardian đọc được fixture và danh sách quyền, blocker, owner có ngày kiểm tra.
- [ ] **H01 — Hosted E2E · M1 lead, M2/M3 review · 2–4h · B08/C07.** Chuẩn bị hạ tầng từ ngày 1. Sau các gate local, triển khai khi có quyền, cấp tài khoản thử, test browser từ mạng ngoài, xác thực quyền truy cập, TLS, cookies/CSRF, SSE, rate limit, media, AI core, checkout mock và health. **Đóng khi** người ngoài môi trường dev tự hoàn thành ca demo, và có owner duy trì tới 11/12.
- [ ] **R01 — Release và gói nộp · 3h/cả đội · A09/B08/C07/H01.** M1 tái lập từ fresh clone và đóng reports, M2 quay video/slide/PDF, M3 review security/claims. Trưởng nhóm kiểm ZIP, quyền truy cập và nộp. **Đóng khi** cả gói được kiểm trên môi trường mới và có bằng chứng bàn giao. Việc nộp do trưởng nhóm thực hiện hoặc được ủy quyền rõ ràng.

### 4.2 Member 1 — AI Platform, Agentic RAG và tích hợp · 31h

| TODO | Giờ · phụ thuộc | Thứ tự code → test → bằng chứng đóng |
|---|---|---|
| [ ] **A01** Scaffold và contracts | 2h · S00 | Tạo AI service, request context, health/readiness, đọc schema và fixture chung. Viết smoke cho auth và bad input. Chạy local test trong môi trường sạch. |
| [ ] **A02** DeepSeek/Gemini | 3h · A01 | Đặt seam interface cho model → adapter mock → adapter thật → schema/timeout/budget. Test invalid JSON, tool results sai schema, hết quota và deterministic fallback. Ghi model IDs, quyền và smoke thật từng provider. |
| [ ] **A03** Supabase và ingestion | 4h · A01 | Migrations/seed hai tenant → RLS/Storage → parser/chunk/version → Gemini embedding → pgvector/FTS. Test query tenant B, document stale, re-ingest idempotent và vector dimension mismatch. |
| [ ] **A04** Agentic retrieval | 4h · A03 | Dense/FTS/RRF → rerank → citation → Tavily public fallback. Chạy gold set và xuất Recall/MRR/nDCG/latency. Test insufficient evidence, private query và timeout. |
| [ ] **A05** Graph và SSE | 5h · A01/A02 | Dựng tracer route trước, sau đó typed multi-intent DAG → checkpoint/HITL → SSE/cursor. Test năm route, multi-intent, clarify, resume và reconnect không duplicate. |
| [ ] **A06** ACL, memory, cache | 3h · A04/A05 | Chốt tool registry, policy filter, consent/delete và versioned Redis cache. Test tenant isolation, logout, invalidation và Redis outage. |
| [ ] **A07** Sales A2A client | 3h · A05/B02 | Pin spec/SDK → gọi Sales service độc lập → map task/artifact/context → handle timeout/cancel. Đóng bằng exchange thực qua hai process, peer auth và artifact có nguồn. |
| [ ] **A08** Evaluation/LangSmith | 4h · A04/A05 | Validator tất định → Gemini judge → bounded repair → dataset và redaction. Chạy offline eval, lưu score theo split và smoke LangSmith theo quyền. |
| [ ] **A09** Tích hợp luồng đầy đủ | 3h · A06/A07/A08/B04/C04 | Dùng contract thật nối domain, A2A, Guardian và SSE; chạy happy/deny/unknown. Chứng minh service mock provider chỉ mở sau approval, status cập nhật sau commit. |

### 4.3 Member 2 — Domain Agents, Sales A2A, voice/OCR và Web · 28h

| TODO | Giờ · phụ thuộc | Thứ tự code → test → bằng chứng đóng |
|---|---|---|
| [ ] **B01** Workspace shell | 3h · S00 | Next.js, login/session, route và menu theo role, mock clients. Browser smoke login/logout và thử tài khoản tenant B. |
| [ ] **B02** Shopping/Sales | 5h · S00/A01 | Seed catalog → tool query/compare → quote snapshot → order/reply draft → Sales A2A server. Test cap gồm phí, stale quote, tenant B và owner confirm. Cung cấp A2A fixture sớm cho M1. |
| [ ] **B03** Personal/Finance | 4h · S00/A01 | Ledger/budget query → totals/affordability → task draft/confirm → reminder consumer. Test ledger trống, tháng đổi theo timezone và event retry đúng một task. |
| [ ] **B04** Payment Assistant | 2h · S00/A01 | List order → draft proposal → typed review/status. Dùng fixture M3, test API chỉ có capability đề xuất/đọc. |
| [ ] **B05** Voice/OCR/QR | 4h · B01 | Record/upload → validation/worker → STT tiếng Việt → OCR/QR → editor/retention. Đo mẫu tiếng Việt, test mismatch và file hết hạn/xóa. |
| [ ] **B06** Domain cards | 4h · B01/B02/B03/B04 | Gắn tools và kết quả lên chat/cards, trạng thái lỗi, citation và role. Test dữ liệu cấu trúc qua browser mobile/desktop. |
| [ ] **B07** Review và Audit UI | 3h · B06/C02 | Hiện exact terms/fee/expiry, xác nhận/từ chối, stale/reapprove, status canonical và audit. M3 review hành động nhạy cảm. |
| [ ] **B08** Playwright và UX review | 3h · B05/B07/A09 | Có thể viết test trước với fixture. Đóng bằng full browser E2E, mic/upload và edit, keyboard/focus, hai tenant, SSE reconnect, deny/unknown và receipt. |

### 4.4 Member 3 — Idea 1, Guardian, protocol, payment và IBM · 30h

| TODO | Giờ · phụ thuộc | Thứ tự code → test → bằng chứng đóng |
|---|---|---|
| [ ] **C01** Spike AP2/A2A/provider | 4h · S00 | Đối chiếu AP2 spec/sample → proof fixture ứng viên → A2A Guardian contract → SePay capability, phí/quota và account eligibility. Xuất profile/version/command/output hoặc blocker trước khi đội phụ thuộc runtime. |
| [ ] **C02** Approval và policy Go | 6h · S00/C01 | Pure policy với clocks fixture → proposal hash/version → approve/reject/revoke API → audit reasons. Viết trước test sai terms, identity, expired/revoked, budget, CSRF và replay. |
| [ ] **C03** FSM và mock provider | 4h · S00 | Migrations/constraints → reservation → operation/outbox → mock checkout và authenticated test events → reconciliation. Test trên Postgres thật với nghẽn/race và khóa nghiệp vụ. |
| [ ] **C04** AP2 verifier và A2A Guardian | 4h · C02/C03 | Tích hợp verifier đã chốt → adapter auth/binding → A2A review endpoint → valid/invalid proof qua service thật. Reviewer M1 hoặc M2 chạy lại; proof fail giữ provider counter bằng 0. |
| [ ] **C05** SePay sandbox | 4h · C01/C03 | Dựng provider adapter, signed form, IPN và lookup bằng fixture chính thức; kiểm unknown, mismatch và retry. Kích hoạt test tài khoản sandbox chỉ khi C04, quyền và callback đạt. Ghi riêng trạng thái fixture và sandbox thật. |
| [ ] **C06** IBM AML benchmark | 4h · S00 | Import/manifest → temporal split → baseline + model → held-out report → mapping fixture. Việc xác minh quyền/dữ liệu bắt đầu ngày 1. Không truy cập được dữ liệu thì giữ script và đánh dấu benchmark `BLOCKED`. |
| [ ] **C07** Risk, audit và security | 4h · C04/C05/C06 | Gắn advisor vào policy, thêm reason/evidence, state transition audit, redaction, kiểm callback/reconcile và replay. C05/C06 ngoài môi trường local có thể `BLOCKED`; chạy mọi test local khả dụng và giữ nguyên trạng thái gate ngoài. |

## 5. Roadmap và cách build theo checkpoint

**Đường găng đã rà.** 27 ticket có dependency hợp lệ. Ba nhánh hội tụ tại **A09 → B08 → H01 → R01** gồm `A03→A04→A08`, `A02→A05→A08` và `C01→C02→C04`; `C05/C06/C07` cũng khóa H01. Đường dài nhất theo DAG khoảng **28 giờ lý thuyết** khi bỏ qua giới hạn mỗi người chỉ làm một việc. Lịch thực tế dựa trên thời lượng của từng member, quyền truy cập và thứ tự tích hợp.

| Ngày GMT+7 | Member 1 | Member 2 | Member 3 | Điều kiện ra mốc |
|---|---|---|---|---|
| **29/11 — Nền và freeze** | S00, A01/A02, mở A03. Kiểm host và quyền cloud. | S00, B01, nửa đầu B02. | S00, phần chính C01, mở C03 và xác minh nguồn IBM. | Toolchain/health, fixture ba ngôn ngữ, auth/tenant basics và log blocker. |
| **30/11 — Tracer bullet** | A03/A04 baseline và route mỏng A05. | Chốt B02/B03/B04. | Chốt C01/C03, phần chính C02. | Từ browser nhập yêu cầu mẫu → quote/finance → proposal → mock review → pending → receipt đã xác thực. Nếu phần C02 đầu tiên chưa qua test, đánh dấu mốc chưa đạt. |
| **01/12 — Multi-agent thật và proof** | Chốt A04/A05, bắt đầu A06/A07. | B05/B06, chuẩn bị test review. | Chốt C02, C04, bắt đầu pipeline C06. | Năm capability có đường chạy, media thử bằng dữ liệu tiếng Việt, exchange Sales và proof test được ghi theo trạng thái thực. |
| **02/12 — Integration, eval và security** | Chốt A06/A07/A08; nối A09. | B07, viết/chạy B08 với fixture, chuẩn bị gói demo. | Chốt C06, C05 và phần chính C07. | Proof, eval và IBM có evidence hoặc blocker. Receipt flow, deny và unknown sẵn sàng cho full E2E. |
| **03/12 — Release và nộp** | Chốt A09, dẫn H01/R01. | Full B08, PDF/slide/video, thử tài khoản giám khảo. | Chốt C07, chạy lại hard gates và đọc audit. | Mục tiêu nội bộ **16:00 release candidate**, **19:00 bàn giao gói nộp**. Hạn ngoài **23:59:59**. |

### Build từng bước

1. **Khởi động S00.** Chạy `git status --short --branch`, xác minh `docker info`, `docker compose version`, `corepack --version`, `py -3.11 --version`, `uv --version`, `go version`, `ffmpeg -version`. Chốt lockfile và health command. Ghi điều kiện sử dụng host/API ở mức quyền và quota.
2. **Freeze fixtures trước.** JSON Schema và worked example cho quote, budget, proposal, approval, decision và status. Cả ba lane viết test parser độc lập với service teammate; kiểm phạm vi tenant và errors.
3. **Tracer bullet một checkout mock.** Thứ tự test đỏ: chưa có approval → `0` checkout; approval đúng → `1` checkout dù retry; redirect → vẫn pending; event mock xác thực → `PAID`; replay → một ledger posting. Dựng code tối thiểu qua API và browser trước, rồi mở rộng theo spec.
4. **Thay từng fixture bằng seam thật.** Domain tools, Supabase/RAG, DeepSeek/Gemini/Tavily, A2A, AP2 verifier, STT/OCR rồi SePay opt-in. Mỗi lần thay chạy lại test seam và tracer. Lưu evidence tại bước đổi để xác định phần nào vẫn mock.
5. **Mỗi ticket theo vòng test đỏ → code tối thiểu → test xanh → review.** Giữ assertion trên public API, SDK exchange, DB invariant hay browser outcome tương ứng. Reviewer kiểm hai trục **spec** và **coding/security standards**. Ghi command, môi trường, exit code, evidence, commit và rollback vào ticket.
6. **Release.** Chạy full suite và fresh clone; phân loại known gaps; deploy khi có quyền; kiểm tài khoản giám khảo, smoke ngoài mạng và chốt hiện vật. Với migration có dữ liệu, backup/restore và forward fix theo runbook. Với checkout `UNKNOWN`, đối soát trước khi đổi mode hoặc retry.

**Quy ước nhóm.** Ba nhánh đề xuất `feat/ai-platform`, `feat/domain-assistants`, `feat/guardian-payment`. Họp tích hợp 15 phút/ngày để xử lý contract/migration và blocker. Ưu tiên hạ tầng, proof và provider access từ ngày đầu. Khi thiếu thời gian, hoãn P1 và phần polish trước. Một milestone có gate thiếu bằng chứng được ghi là chưa đạt; demo mock có thể tiếp tục với nhãn rõ.

## 6. Test case, traceability và tiêu chí hoàn thành

| ID | Case và kết quả bắt buộc | Owner |
|---|---|---|
| T01 | Cả năm prompt đơn miền gọi đúng tool, tenant và render đúng result. | M1/M2 |
| T02 | Intent mua + finance + payment + personal có đúng DAG, đúng facts và side effect đúng một lần. | M1 |
| T03 | Intent mơ hồ hoặc thiếu merchant/amount yêu cầu clarify hoặc abstain. | M1 |
| T04 | Dữ liệu thiếu hoặc stale giữ đúng source/version và hiển thị bất định. | M1 |
| T05 | Tenant B qua API/tool/RAG/cache/memory không đọc tài nguyên tenant A. | M1/M2 |
| T06 | Số tiền transcript/OCR đọc sai được preview và sửa trước review; chưa cấp checkout. | M2 |
| T07 | Nội dung tài liệu, QR hoặc peer không thể đổi policy hay cấp quyền. | M1/M3 |
| T08 | Peer không được tin cậy, malformed hoặc timeout cho lỗi/partial an toàn. | M1/M3 |
| T09 | AP2 proof hoặc terms sai bị deny, checkout counter `0`. | M3 |
| T10 | Proof và approval hợp lệ có đúng một lần mở sandbox/mock checkout theo mode test. | M3 |
| T11 | Proof hết hạn hoặc đã revoke bị chặn, counter `0`. | M3 |
| T12 | Hai reservation đồng thời không thể vượt budget. | M3 |
| T13 | Mismatch user/agent/merchant/amount bị deny. | M3 |
| T14 | Approval cũ sau khi quote/version/hash đổi buộc duyệt lại. | M2/M3 |
| T15 | Retry, idempotency trùng và conflict xử lý đúng; chỉ một operation. | M3 |
| T16 | Callback giả, trùng hoặc đến lệch thứ tự giữ đúng FSM. | M3 |
| T17 | Callback hợp lệ nhưng sai amount/order/environment không chốt `PAID`. | M3 |
| T18 | Timeout mơ hồ vào `UNKNOWN`, giữ reservation và đối soát bằng order ref. | M3 |
| T19 | Redirect/screenshot chỉ ảnh hưởng UI hướng dẫn; canonical payment state giữ nguyên. | M2/M3 |
| T20 | Kết quả model sai số tiền/trạng thái hoặc đề nghị vượt quyền bị chặn. | M1/M3 |
| T21 | Cache stale hoặc Redis down vẫn giữ đúng authority và ACL. | M1/M3 |
| T22 | Reject/revoke chặn action chưa gửi. Operation đã gửi đi theo đối soát. | M3 |
| T23 | Secret/PII fixture không xuất hiện trong trace, log hoặc response đã lọc. | M1/M3 |
| T24 | IBM temporal split, features và benchmark tái lập với manifest, seed và hash. | M3 |
| T25 | Fresh clone xây dựng và chạy offline seed/demo qua app thật. | M1/M2 |
| T26 | Thiếu sandbox credential hiển thị `BLOCKED` và hệ thống vẫn chạy mock. | M3 |
| T27 | `PAID` replay chỉ một ledger posting, một fulfillment và một reminder được phép. | M2/M3 |
| T28 | Media hết hạn và memory đã xóa mất quyền đọc, index/cache được cập nhật. | M1/M2 |
| T29 | Callback và reconciliation đồng thời hội tụ một payment state và một outbox event hợp lệ. | M3 |
| T30 | Hết model/tool budget dừng graph, hiển thị safe partial, không phát sinh action ngoài quyền. | M1 |

**Mapping spec.** `FR-SHOP/US01 → B02/A09 → T01/T02`; `FR-FIN/US02 → B03 → T01/T02/T12`; `FR-PERS/US03 → B03 → T15/T27`; `FR-SELL/US04 → B02/A07 → T05/T08`; `FR-MEDIA/US05 → B05 → T06/T28`; `FR-ORCH/US06 → A05/A09 → T01–T03/T30`; `FR-PAY/US07/US09 → B04/B07/C02–C05 → T09–T19/T29`; `FR-GUARD/US08 → C02–C07 → T07/T09/T11–T18/T20/T22/T23`; `FR-EVAL/US10 → A08 → T04/T20/T23`; `FR-RAG/US11 → A03/A04 → T04/T05`; `US12 → C06 → T24`; `US13 → A07/C04 → T08–T10`; `US14 → A06/B05 → T05/T21/T28`; `US15 → A02/A08/H01/R01 → T25/T26/T30`.

### Suites và cách chạy dự kiến

- **CI mặc định:** lint/typecheck web, pytest, `go test ./...`, Vitest, contract fixtures, scan secret/dependency, isolated migrations và RLS, Playwright mock. Môi trường không cần paid keys. S00 tạo `setup`, `dev`, `seed`, `test`, `test-security`, `eval`, `demo`, `down` qua Make hoặc PowerShell tương đương, rồi ghi lệnh thật trong README/RUNBOOK.
- **Local integration:** Postgres/pgvector, Redis, Supabase Auth/Storage, A2A qua hai process, AP2 verifier đúng revision, media CPU, signed mock events. Kiểm tải local 10/25 requests đọc đồng thời và lưu latency/error.
- **Opt-in ngoài môi trường local:** provider/model smoke theo quyền, SePay sandbox qua account/callback được phép, LangSmith redacted trace và hosted E2E qua tài khoản giám khảo. Mỗi suite ghi mode, fixture, commit và kết quả riêng.
- **Eval held-out:** tối thiểu 50 prompt đơn miền, 20 prompts đa miền, 30 RAG queries, 25 security/payment cases, 10 voice/OCR samples, 10 provider events và IBM temporal test. Mục tiêu route accuracy ≥90%, grounded task success ≥85%, Recall@5 ≥80%, citation/numeric/status deterministic checks 100%. Báo MRR/nDCG, STT WER/CER, exact field match, token/chi phí và latency. Policy p95 mục tiêu <100 ms local ngoài mạng; AI đơn giản <12 giây p95; tác vụ dài có progress.

**Gate bắt buộc.** `0` lời gọi hoặc descriptor checkout trái phép, `0` khoản ghi trùng, `0` secret exposure, mọi hard policy test đạt. Lỗi tiền/trạng thái, lỗi bảo mật cao/nghiêm trọng và gate bắt buộc thiếu đều giữ trạng thái chưa hoàn thành. Dùng `PASS`, `FAIL`, `SKIP`, `BLOCKED` theo test/môi trường. Chỉ ghi `PASS` khi có lệnh, output và bằng chứng đúng cấp.

## 7. Spec-driven docs, bàn giao và vận hành

| Mốc | Tài liệu phải có | Owner |
|---|---|---|
| **S00** | `PLAN.md`, `specs/constitution.md`, `docs/product/PRD.md`, `CONTEXT.md`, `OPEN_QUESTIONS.md`, `STATUS.md`, `AGENTS.md`, `docs/engineering/skill-inventory.md`. Dùng glossary cho Proposal, Approval, Authorization, Checkout, Payment State và Settlement; `CONTEXT.md` dẫn sang glossary khi thuật ngữ được ổn định. | M1 lead, M2/M3 đồng tác giả |
| **Spec freeze** | `specs/{001-workspace,002-rag,003-agentpay}/{spec,plan,tasks}.md`; ADR stack, identity, protocol, provider, data/privacy; `packages/contracts/openapi.yaml` và JSON Schema/fixtures; ticket Markdown theo ID có blocker. | M1 orchestration/RAG, M2 workspace/media, M3 Guardian |
| **Theo lát cắt** | `docs/architecture/{ARCHITECTURE,AGENT_WORKFLOW,RAG_DESIGN,ap2-profile,a2a-profile}.md`, `docs/api/API.md`, `docs/data/{DATA_MODEL,AML_DATA_CARD}.md`, `docs/security/{THREAT_MODEL,PAYMENT_SECURITY,PRIVACY}.md`, `docs/product/DESIGN.md`, `docs/research/{compatibility,sources}.md`. | Owner theo subsystem |
| **Verify** | `docs/testing/{TEST_PLAN,TRACEABILITY,TEST_REPORT,EVAL_REPORT}.md`, README, `.env.example`, `docs/engineering/RUNBOOK.md`; lệnh chạy PowerShell và Linux đã kiểm. | M1 tổng hợp, M2/M3 ghi test evidence |
| **Handoff** | `docs/demo/{DEMO_SCRIPT,PITCH,THIRD_PARTY}.md`, hướng dẫn giám khảo PDF ≤1 trang A4, source ZIP, slides PDF ≤10 trang, video MP4 ≤3 phút. | M2 dựng hiện vật, M1 kiểm URL/build, M3 review claims |

**Workflow skills.** `using-superpowers` định hướng discovery → design → writing-plans → verification. `ask-matt` định tuyến `grill-with-docs` → spec → tracer-bullet tickets; tracker Markdown local đã chốt, setup repo nằm trong S00. Hai file `setup-pstack` được kiểm cùng SHA-256; chúng cấu hình `~/.cursor/rules/pstack-models.mdc`, rule chưa tồn tại tại thời điểm kiểm tra. Cấu hình Cursor nằm ngoài đường găng dự án và phụ thuộc phiên thực thi, model map và xác nhận riêng theo skill. `diagnosing-superpowers` dành cho ca điều tra phiên có vấn đề quan sát được; việc rà bản plan hiện tại đã dựa trực tiếp vào repo.

**Runbook.** Cấu hình an toàn mặc định `PAYMENT_MODE=mock`, `ENABLE_LIVE_PAYMENTS=false`, trace upload tắt. Theo dõi health, latency, lỗi model/provider, số request bị policy chặn, thời gian pending/unknown, queue và chi phí. Có thao tác đối soát theo order ref, backup/restore DB và thu hồi tài khoản demo. Các phiên bản, credential scopes và fallback models được ghi sau smoke.

**Demo nộp bài.** Trong 3 phút, trình bày bài toán và luồng voice → quote A2A → finance → approval → checkout/biên nhận; cho thấy một lần Guardian chặn điều khoản sai bằng reason code và counter `0`; kết bằng OCR/QR mismatch và audit. Tách rõ dữ liệu thật sự đo được, dữ liệu tổng hợp, checkout mock và sandbox đã kiểm. Test link bằng tài khoản giám khảo ngoài mạng phát triển trước khi đóng gói. [Đề thi MoMo](https://techday.momo.vn/topic.html) · [Thể lệ chính thức](https://techday.momo.vn/assets/docs/the-le-cuoc-thi.pdf)

**Bằng chứng của lần lập kế hoạch:** đã đọc bản `PLAN.md` hiện tại, rà 27 ticket và đồ thị phụ thuộc, đối chiếu 18 mục master prompt, 10 FR, 15 US và 30 test IDs. Chưa có test ứng dụng để chạy ở baseline này.  
**Rủi ro cần giải quyết từ S00:** Docker engine, tương thích AP2 verifier, quyền host/cloud và điều kiện SePay sandbox. Nhanh nhất để giảm rủi ro là freeze fixture chung và làm tracer bullet song song với các spike có owner.
