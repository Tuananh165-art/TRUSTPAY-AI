# CHANGELOG — TRUSTPAY AI (M1 + M2 Agent Platform & Workspace)

> **Scope:** Member 1 (`S00`, `A01`–`A09`) + Member 2 (`B01`–`B08`) on branch `multiagent`.  
> **Strict Boundary:** `PLAN.md` and `TRUSTPAY_AI_MASTER_PROMPT_CODEX.md` remain unmodified reference inputs; zero Member 3 (`AgentPay Guardian`, `services/guardian/`, `services/protocol-adapter/`, `specs/003-agentpay/`, `supabase/migrations/0100+`, Go/AP2/SePay/IBM AML) files were created or modified.

---

## [1.1.0] — 2026-11-29 · Audit Hardening, Full Traceability & Documentation Sync

### Fixed & Hardened
1. **Runtime Config Alias `AI_PROVIDER_MODE="live"` (`services/ai/app/core/config.py`, `.env.example`, `services/ai/tests/test_llm_adapters.py`):**
   - **Root Cause:** `.env.example` and multiple docs documented `AI_PROVIDER_MODE=live`, whereas `Settings.AI_PROVIDER_MODE` only accepted `Literal["mock", "real"]`, which would raise a Pydantic `ValidationError` when switching to live API keys.
   - **Change:** Added `@field_validator("AI_PROVIDER_MODE", mode="before")` normalizing `"live"` → `"real"` cleanly, updated `.env.example` comment, and added unit test `test_ai_provider_mode_live_alias_normalizes_to_real` (`98 passed` pytest).
2. **`MemoryRepository` Corpus Auto-Ingest on Startup (`services/ai/app/main.py`):**
   - **Root Cause:** `_lifespan` previously ingested `data/corpus/*.md` into `MemoryRepository` only when `AI_PROVIDER_MODE == "mock"`.
   - **Change:** Enabled startup corpus ingestion whenever `isinstance(repo, MemoryRepository)` regardless of `AI_PROVIDER_MODE`, so live LLM testing with `STORAGE_BACKEND=memory` still has the curated corpus indexed immediately.
3. **Documentation & Path Synchronization Across Specs/ADRs/Runbooks:**
   - Synced Wave-1 planned module names to actual Wave-2 implemented paths (`app/sales_a2a_server.py`, `app/clients/sales_a2a_client.py`, `app/clients/guardian_client.py`, `app/tools/*_tools.py` + `app/graphs/subgraphs.py`, `app/media/{validators,stt,ocr,qr}.py`, `app/evaluation/langsmith_eval.py`).
   - Replaced erroneous `GUARDIAN_MODE=http` reference in `docs/engineering/PRACTITIONER_NOTES.md` with the actual `PAYMENT_MODE=sandbox` + `GUARDIAN_INTERNAL_URL=http://127.0.0.1:8080` switch in `app/main.py`.
   - Updated `docs/engineering/skill-inventory.md` to reflect all 14 swarm leads/verifiers across Waves 1–3 (`swarm_pane` + `swarm_monitor`).
   - Added explicit `[x]` ticket status, verified commands, actual deliverables, and rollback notes in `specs/001-workspace/tasks.md`, `specs/002-rag/tasks.md`, and `STATUS.md`.

---

## [1.0.0] — 2026-11-28 · Initial M1 + M2 Implementation & Bugfix Log

### Baseline & Architectural Adjustments
- **Git Drift Handled Safely:** Anchored all schemas, fixtures (`packages/contracts/fixtures/worked_example.json`), and tickets on `PLAN.md v2.0` (`origin/main` `b961574`) while keeping local `PLAN.md` (`v1.0` at `6e8a748`) and `TRUSTPAY_AI_MASTER_PROMPT_CODEX.md` untouched (avoiding merge conflicts with Member 3).
- **7 Practitioner Adjustments Documented ([PLAN_AUDIT_M1_M2.md](docs/product/PLAN_AUDIT_M1_M2.md), ADRs `0001`–`0003`):**
  1. Modular monolith (`services/ai`) instead of 8 fragmented microservices.
  2. Real 2-process Sales A2A server (`services/ai/app/sales_a2a_server.py`, `:8002`) from shared package using `a2a-sdk==1.3.1`.
  3. Zero-Docker `MemoryRepository` + `InMemoryVersionedCache` parity alongside Supabase SQL migrations `0001`–`0099` and `PostgresRepository`.
  4. Dual Vietnamese FTS (`simple` accent-preserving + `unaccent`) alongside 768-dim dense cosine + RRF + rerank.
  5. Deterministic Vietnamese VND currency parser (`1,5 triệu`, `1.5tr`, `1tr5`, `1500k` → `int`) verified with Hypothesis property tests.
  6. Monotonic-cursor `RunManager` SSE replay (`Last-Event-ID` / `?cursor=`) + LangGraph `interrupt()`/`Command(resume=...)`.
  7. Typed `GuardianClient` port seam (`MockGuardianClient` labeled `MOCK_GUARDIAN_FIXTURE` + `HttpGuardianClient` for M3 `:8080`).

### Defects Found & Fixed During Wave 2 / Wave 3 Verification
1. **`services/ai/app/tools/sales_tools.py:41` (`AttributeError` in merchant KB search):**
   - *Cause:* Accessed nonexistent `hit.chunk_index` on `KnowledgeSearchHit`.
   - *Fix:* Replaced with `hit.chunk_id` and `hit.section`; verified via `sales_tools.search_merchant_kb`.
2. **`services/ai/app/graphs/router.py` & `services/ai/app/llm/mock_providers.py` (Routing accuracy `60/70` → `70/70`):**
   - *Cause:* (a) `payment` required SKU/order ref for valid standalone payment-review prompts (`sd-43..50`) and misclassified `"nhắc việc thanh toán..."` (`sd-29`); (b) `if has_sales or has_buy:` injected `sales` into ambiguous `"Mua giúp tôi cái đó ngay đi."` (`cd-05`/`cd-14`), bypassing clarification; (c) missing Vietnamese merchant reply phrases (`"khách hàng"`, `"soạn phản hồi"`, `"kiểm tra kho"`).
   - *Fix:* Updated keyword rules, vague-demonstrative detection, and standalone payment-review slot rules; `run_eval.py` routing jumped to `70/70 (100.00%)` (`dev=40/40`, `held_out=30/30`).
3. **`services/ai/app/graphs/runner.py` (SSE reconnect clarification replay):**
   - *Cause:* Reconnecting to a paused clarification run did not replay historical `clarification.required` state reliably.
   - *Fix:* Ensured `RunManager.subscribe` replays buffered `seq > cursor` events cleanly; verified in `test_sse_cursor_replay_without_duplicate_or_loss_and_http_clarify`.
4. **`services/ai/app/graphs/router.py`, `subgraphs.py`, `orchestrator.py` (North-Star end-to-end flow):**
   - *Cause:* North-Star prompt `"Tìm bàn phím dưới 1,5 triệu... mua giúp tôi nếu phù hợp và nhắc tôi ngày giao"` omitted `payment` draft proposal and did not emit `quotes` / `proposal` payloads inside SSE events for immediate UI card hydration.
   - *Fix:* Routed concrete product+budget purchase requests through `['shopping', 'finance', 'payment', 'personal']` (preserving vague clarify), and emitted up to 3 `QuoteSnapshot`s in `agent.completed` `payload.quotes` + full `proposal` in `proposal.ready`.
5. **`apps/web/src/components/chat/ChatWorkspace.tsx` (Catalog fallback query):**
   - *Cause:* Unfiltered `getCatalogProducts(token, { limit: 3 })` fallback dropped `KB-PRO-02` (`1,510,000 ₫` over-cap) in favor of `MOUSE-01`.
   - *Fix:* Passed `q: lastQueryRef.current` to `getCatalogProducts` so keyboard queries surface `KB-COMPACT-03`, `KB-MECH-01`, and `KB-PRO-02` (falling back to unfiltered only if empty).
6. **`services/ai/app/api/routes_guardian_proxy.py` (Automatic post-`PAID` reminder `T27`):**
   - *Cause:* `apply_mock_payment_event` synced order status to `PAID` without triggering Personal Assistant's idempotent paid-order reminder.
   - *Fix:* Wired `personal_tools.create_paid_order_reminder(...)` (+2 days `09:00 Asia/Ho_Chi_Minh`, `business_key=paid_reminder:{order_id}:{payment_id}`) so `PAID` replay creates exactly 1 reminder.
7. **`apps/web/src/components/media/OcrQrUploadModal.tsx` (Valid 1×1 PNG payload):**
   - *Cause:* Synthetic `MINIMAL_1X1_PNG_BYTES` had an invalid `IDAT` CRC checksum, failing Pillow verification when submitting a VietQR test payload without an image file.
   - *Fix:* Replaced with Pillow-verified 70-byte 1×1 PNG byte array.
8. **`services/ai/app/media/validators.py` (HTTP 400 on corrupt PNG chunks):**
   - *Cause:* Pillow `verify_img.verify()` raised `SyntaxError` on corrupt PNG chunks, returning HTTP `500 INTERNAL_ERROR` instead of `400`.
   - *Fix:* Caught `(SyntaxError, UnidentifiedImageError, Image.DecompressionBombError, OSError, ValueError, struct.error)` and raised `ValidationAppError(..., code="CORRUPT_IMAGE", status_code=400)`.
9. **`apps/web/src/components/review/PaymentReviewView.tsx` & `GuardianAuditView.tsx` (Stale React Query cache after `PAID`/`revoke`):**
   - *Cause:* 10s `staleTime` caused Workspace `PersonalPanel` and `FinancePanel` to briefly display pre-payment data when navigating back from `/review/[proposalId]` or `/audit`.
   - *Fix:* Invalidated `["finance"]`, `["personal"]`, and `["sales"]` query keys on `approve`/`reject`/`mock-event`/`reconcile`/`revoke`.
10. **`apps/web/vitest.config.ts` & `apps/web/playwright.config.ts` (Test discovery paths):**
    - *Fix:* Aligned Vitest `include` to `__tests__/**/*.test.{ts,tsx}` and Playwright `testDir` to `./e2e`.
