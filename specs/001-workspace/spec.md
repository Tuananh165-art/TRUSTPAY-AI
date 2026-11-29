# Feature Specification `001-workspace` — Multi-Agent Workspace, 5 Assistants, Sales A2A & Media (M1 + M2)

**Status:** Frozen for Implementation · **Date:** 2026-11-28 · **Owners:** M1 (Orchestrator/Core/Eval) + M2 (Domain Assistants/Sales A2A/Media/Web UI)  
**Authoritative References:** [specs/constitution.md](../constitution.md) · [docs/product/PRD.md](../../docs/product/PRD.md) · `packages/contracts/`

---

## 1. Scope & Boundary

This specification covers the complete **M1 + M2** workspace:
- **M1:** FastAPI core scaffold, `RequestContext` auth, integer VND + VN currency parser, `DeepSeekAdapter`/`GeminiAdapter`/`MockLLMProvider`, bounded LangGraph multi-intent orchestrator, `RunManager` SSE cursor stream, Sales A2A client, deterministic + Gemini Evaluation Agent, redacted LangSmith/local telemetry.
- **M2:** 5 domain assistants (Shopping, Finance, Personal, Sales, Payment proposal client), separate **Sales A2A server** process (`8002`), Vietnamese Voice STT / Invoice OCR / QR decoder with 24h ephemeral retention, and Next.js unified workspace + Payment Review + Guardian Audit + Settings UI.
- **Boundary with M3 (`003-agentpay`):** M1/M2 integrates with AgentPay Guardian solely via `GuardianClient` port (`MockGuardianClient` default in local/CI; `HttpGuardianClient` when M3 Go service is running on `:8080`).

---

## 2. Functional Requirements & User Stories

| FR | User Stories | Required Behavior & Invariants |
|---|---|---|
| **`FR-ORCH`** | `US06`, `US13`, `US15` | Normalize VN input & media refs; Gemini advisory router proposes `{intents, missing_slots, proposed_steps, risk_hints}`; Pydantic validates enums/acyclic DAG (`max 5 tasks`, `depth <= 2`, `<= 4 tool calls/agent`, `<= 12 global`, `<= 2 Tavily`); parallel read-only branches; sequential proposal drafts; LangGraph checkpoint + `interrupt()` for clarification; monotonic-cursor SSE; `DEGRADED` fallback when LLM fails. |
| **`FR-SHOP`** | `US01` | Tools: `search_catalog`, `get_product`, `compare_quotes`, `web_search` (Tavily), `draft_cart`. Returns `<= 3` options with `unit_price_vnd`, `fee_vnd`, `total_vnd`, stock, freshness, `expires_at`, and `EvidenceRef`. Compares fee-inclusive `total_vnd` against `per_tx_cap_vnd` (`1,500,000`) and `available_vnd` (`2,300,000`). `provider_call_count == 0` before approval. |
| **`FR-SELL`** | `US04`, `US13` | Runs inside `services/ai` for merchant UI AND exposes standalone **Sales A2A Server** (`:8002`, skill `merchant_catalog_quote`). Tools: `search_merchant_kb`, `get_inventory`, `draft_order`, `draft_customer_reply`. Strictly scoped to caller's `tenant_id` (Tenant B receives `403`/empty on Tenant A resources). Order confirmation requires `POST /orders/{id}/confirm` by `merchant` role with `expected_version` & `Idempotency-Key`. |
| **`FR-FIN`** | `US02`, `US12` | Tools: `get_ledger_summary`, `get_budget`, `calculate_affordability`, `categorize_expense`, `draft_budget`. Computes monthly totals in `Asia/Ho_Chi_Minh` using integer VND (`budget=3,000,000`, `spent=600,000`, `reserved=100,000`, `available=2,300,000`). `user-a-empty` returns explicit insufficient-data state—never guesses balances. Never mixes IBM synthetic AML data into personal ledger totals. |
| **`FR-PERS`** | `US03` | Tools: `list_tasks`, `draft_task`, `create_task`, `list_reminders`. All timestamps stored UTC, displayed `Asia/Ho_Chi_Minh`. Confirming a draft via `POST /tasks/{id}/confirm` with `Idempotency-Key` creates exactly one task. Post-`PAID` delivery reminder consumer deduplicates by business key `(order_ref, event_type)` so payment event replays create at most 1 reminder (`T27`). |
| **`FR-PAY`** | `US07`, `US09`, `US15` | Tools: `list_orders`, `draft_payment`, `request_guardian_review`, `get_payment_status`. Constructs proposal inputs from authoritative quote/order snapshots and delegates evaluation/approval/checkout to `GuardianClient`. Cannot hold provider secrets or set `PAID`. |
| **`FR-EVAL`** | `US10`, `US15` | Deterministic checks run **before** Gemini judge: JSON schema, `EvidenceRef.id` existence, integer VND numeric equality, canonical status consistency, forbidden action claims, secret/reasoning redaction (`T23`). Max `2` bounded repair attempts using the same retrieved evidence (zero new tool side effects). |
| **`FR-MEDIA`** | `US05`, `US14` | Explicit user upload/record (`POST /media/audio`, `POST /media/image`). Validates magic bytes, MIME allowlist, byte limit (`<= 10MB`), audio duration (`<= 60s`). Runs STT (`faster-whisper`), OCR (`PaddleOCR` + OpenCV), QR decode. Returns editable preview + per-field confidence + `UNTRUSTED_USER_MEDIA` tag. `expires_at <= 24h`; expired or deleted assets deny reads (`T28`). |

---

## 3. Worked Numeric Acceptance Baseline (`PLAN.md v2.0`)

All shopping, finance, and mock Guardian tests MUST match `packages/contracts/fixtures/worked_example.json`:
- **Tenant A (`user-a-personal`):** `budget_vnd = 3_000_000`, `spent_vnd = 600_000`, `reserved_vnd = 100_000`, `available_vnd = 2_300_000`, `per_tx_cap_vnd = 1_500_000`.
- **Merchant (`merchant-a-techshop`):**
  - `KB-MECH-01`: `unit_price_vnd = 1_200_000`, `fee_vnd = 30_000`, `total_vnd = 1_230_000` -> **PASS** (`<= 1,500,000` cap and `<= 2,300,000` available).
  - `KB-PRO-02`: `unit_price_vnd = 1_450_000`, `fee_vnd = 60_000`, `total_vnd = 1_510_000` -> **EXCEEDS `per_tx_cap_vnd`** (flagged by Shopping & denied if proposed).
  - `KB-COMPACT-03`: `unit_price_vnd = 890_000`, `fee_vnd = 25_000`, `total_vnd = 915_000` -> **PASS**.
- **Post-Checkout (`KB-MECH-01` `PAID`):** `spent_vnd` increases by `1_230_000` (to `1_830_000`), `reserved_vnd` returns to `100_000`, `available_vnd = 1_070_000`. Replaying the `PAID` event produces `0` additional debits, orders, or reminders (`T27`).

---

## 4. Mandatory Test Mapping

`001-workspace` directly satisfies matrix tests: `T01`, `T02`, `T03`, `T05`, `T06`, `T07`, `T08`, `T14`, `T15`, `T19`, `T20`, `T22`, `T23`, `T25`, `T27`, `T28`, `T30`.
