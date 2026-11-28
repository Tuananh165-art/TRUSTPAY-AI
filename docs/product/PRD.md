# Product Requirements Document (PRD) — TRUSTPAY AI (M1 + M2)

**Version:** 1.0 · **Date:** 2026-11-28 · **Sprint:** 29/11–03/12/2026 (GMT+7)  
**Scope:** M1 (AI Platform, Orchestration, Agentic RAG) + M2 (5 Domain Assistants, Sales A2A, Media, Web UI).  
**External Seam:** M3 (`AgentPay Guardian` — `specs/003-agentpay/`).

---

## 1. Product Vision & Problem Statement

**TRUSTPAY AI — Secure Agentic Fintech Workspace** (*"Your AI team. Your money. Your rules."*)

Vietnamese individual users and micro-merchants (hộ kinh doanh) juggle separate shopping apps, personal reminders, accounting spreadsheets, seller chats, and e-wallet/bank transfers. General-purpose AI assistants can search and summarize, but giving an LLM direct payment capability introduces unacceptable risks: hallucinated recipients, prompt injection from merchant descriptions/QR codes, overspending beyond monthly budgets, and duplicate charges.

TRUSTPAY AI solves this with a **unified Vietnamese-first workspace** where five specialized assistants collaborate inside one conversation, **all financial proposals are typed, grounded in verifiable evidence, and deterministically gated by AgentPay Guardian (`M3`) before any checkout occurs**.

> [!IMPORTANT]
> TRUSTPAY AI is an end-to-end verified hackathon prototype/demo (`MoMo Tech Contest 2026`). It makes **zero claims** of official MoMo affiliation, production banking licenses, real money transfer, or official AP2 certification.

---

## 2. Target Personas & Seeded Accounts

| Persona | Seeded ID | Tenant | Role | Primary Jobs-to-be-Done (JTBD) |
|---|---|---|---|---|
| **Individual Buyer (Primary)** | `user-a-personal` | `tenant-a` | `personal` | Speak/type VN shopping & budget queries, compare <=3 grounded options, review immutable checkout terms, approve payments, track receipts & delivery reminders. |
| **Empty-Ledger Persona** | `user-a-empty` | `tenant-a` | `personal` | Verify honest "insufficient ledger data" handling without hallucinated balances (`US02`). |
| **Micro-Merchant Owner** | `user-a-merchant` | `tenant-a` | `merchant` | Manage `merchant-a-techshop` catalog/stock, serve quotes via A2A (`merchant_catalog_quote`), review & confirm draft orders, preview customer replies (`US04`). |
| **Read-Only Reviewer / Judge** | `user-a-reviewer` | `tenant-a` | `reviewer` | Inspect Agentic RAG citations, evaluation checks, Guardian decisions, and audit trails in read-only mode (`Q03`). |
| **Isolation Tenant User** | `user-b-personal` | `tenant-b` | `personal` | Negative isolation test persona (`T05`): owns `merchant-b-other` / `SECRET-B-ITEM`; must never access `tenant-a` data or vice versa. |

---

## 3. North-Star P0 Scenario

**Utterance (Voice or Text, Vietnamese):**  
> *"Tìm bàn phím dưới 1,5 triệu, xem tháng này tôi còn đủ ngân sách không, mua giúp tôi nếu phù hợp và nhắc tôi ngày giao."*

**End-to-End Flow:**
1. **Media & Normalization:** User records audio (or types). Local `faster-whisper` STT produces a transcript; user reviews and optionally edits numeric terms (`"1,5 triệu"` -> `1500000` VND).
2. **Routing & Bounded DAG:** Gemini decision router extracts intents `[shopping, finance, payment, personal]` and builds a bounded DAG (`depth <= 2`).
3. **Parallel Read-Only Execution:**
   - **Shopping** queries internal catalog and calls the independent **Sales Agent A2A server** (`merchant_catalog_quote`), returning <=3 products (`KB-MECH-01` total `1,230,000` VND, `KB-COMPACT-03` total `915,000` VND, `KB-PRO-02` total `1,510,000` VND — flagged as exceeding `per_tx_cap_vnd=1,500,000`) with stock, freshness, and `EvidenceRef`.
   - **Finance** queries authoritative ledger/budget (`budget_vnd=3,000,000`, `spent_vnd=600,000`, `reserved_vnd=100,000`, `available_vnd=2,300,000`) and computes affordability deterministically in code.
4. **Sequential Proposal & Drafts:**
   - **Payment** creates an immutable `PaymentProposal` draft (`KB-MECH-01`, `total_vnd=1,230,000`, `canonical_terms_hash`) and requests Guardian review (`GuardianClient.evaluate_proposal`).
   - **Personal** prepares a delivery reminder draft (without committing until confirmed or `PAID`).
5. **Grounded Evaluation:** Deterministic validator verifies `EvidenceRef` IDs, integer VND numbers, and status consistency; Gemini judge evaluates groundedness/completeness (max 2 repair loops, zero side effects).
6. **Trusted Human Confirmation & Checkout:** User reviews exact server-rendered terms on the **Payment Review** panel (masked merchant ID, item, fee, total, expiry, Guardian reason codes) and explicitly clicks **Xác nhận điều khoản** -> **Mở checkout** (`mock` or opt-in `sepay_sandbox`).
7. **Post-`PAID` Fulfillment:** Only after authoritative `PAID` state (never from redirect or screenshot), Sales confirms the order and Personal creates **exactly one** delivery reminder (deduplicated across retries/replays).

---

## 4. Functional Scope: P0 vs P1 vs Non-Goals

### 4.1 P0 Must-Have Capabilities (M1 + M2)
- **FR-ORCH (M1):** Bounded LangGraph orchestrator, Gemini routing advisor, DeepSeek generation/tool-calling, clarification interrupts (`checkpoint`), monotonic SSE cursor stream, `DEGRADED`/`MOCK` fallback.
- **FR-RAG (M1):** Multi-namespace ingestion (public FAQ, financial education, merchant catalog/policy, private docs), NFC + dual accent/unaccent FTS + pgvector (`768` dim) + RRF + rerank + Tavily public fallback + explicit consent `user_memories` + versioned Redis/fallback cache.
- **FR-EVAL (M1):** Deterministic schema/citation/numeric/status validator + Gemini judge + bounded repair (`<=2`) + redacted LangSmith/local metrics (`T23`).
- **FR-SHOP (M2):** `search_catalog`, `get_product`, `compare_quotes`, `web_search` (Tavily), `draft_cart`; <=3 fee-inclusive options.
- **FR-SELL (M2):** Separate Sales A2A server process (`merchant_catalog_quote`), `search_merchant_kb`, `get_inventory`, `draft_order`, `POST /orders/{id}/confirm` (owner-only), `draft_customer_reply` (preview-only).
- **FR-FIN (M2 read / M3 write):** `get_ledger_summary`, `get_budget`, `calculate_affordability`, `categorize_expense`, `draft_budget` in integer VND, `Asia/Ho_Chi_Minh` monthly boundaries, empty-ledger handling.
- **FR-PERS (M2):** `list_tasks`, `draft_task`, `create_task` (`POST /tasks/{id}/confirm`), `list_reminders`, idempotent post-`PAID` reminder consumer.
- **FR-PAY (M2 + M3 seam):** `list_orders`, `draft_payment`, `request_guardian_review`, `get_payment_status` via `GuardianClient` port + Payment Review & Audit UI.
- **FR-MEDIA (M2):** Controlled record/upload (`audio/*`, `image/*`), validation (MIME/bytes/duration), STT (`faster-whisper`), OCR (`PaddleOCR` + OpenCV) & QR decode, editable preview UI, 24h TTL & delete (`T06`, `T28`).

### 4.2 P1 Deferred Capabilities (Open ONLY after P0 + Security Gates pass)
- External third-party merchant APIs & automated price-watch alerts.
- Google/Microsoft Calendar OAuth sync & external email/SMS customer sending.
- Streaming TTS audio playback & ML-based financial forecasting.
- Public-FAQ semantic cache (strictly prohibited for private/financial namespaces).
- Human-not-present delegated recurring payments in sandbox (requires separate approval & M3 policy spec).

### 4.3 Explicit Non-Goals
- Issuing e-wallets, holding customer funds, or executing real-money bank transfers.
- Collecting real bank credentials, card numbers, PINs, OTPs, or real KYC documents.
- Credit scoring, lending, or personalized investment advice.
- Scraping external e-commerce sites or autonomous browser checkout.

---

## 5. Planned Quality & Performance Targets (Not Yet Measured)

> [!NOTE]
> The metrics below are **planned targets** from `PLAN.md v2.0` §6 and `TRUSTPAY_AI_MASTER_PROMPT_CODEX.md` §8. Zero runtime application metrics have been measured at S00 baseline.

| Metric | Target | Gate Type |
|---|---|---|
| Unauthorized provider calls (`T09`, `T11`, `T20`) | `0` calls | **Hard Release Blocker** |
| Duplicate payment / ledger / reminder (`T15`, `T27`, `T29`) | `0` duplicates | **Hard Release Blocker** |
| Secret / `reasoning_content` / PII trace exposure (`T23`) | `0` exposures | **Hard Release Blocker** |
| Citation ID & deterministic numeric/status checks | `100%` pass | **Hard Release Blocker** |
| Intent route accuracy (held-out 50 single + 20 multi) | `>= 90%` | Quality Target |
| Grounded task success (held-out) | `>= 85%` | Quality Target |
| Retrieval `Recall@5` (30 gold RAG queries) | `>= 80%` | Quality Target |
| Simple AI workflow latency (p95, excluding cold model load) | `< 12s` | Performance Target |
| Local policy check latency (p95, excluding network) | `< 100ms` (M3) | Performance Target |
