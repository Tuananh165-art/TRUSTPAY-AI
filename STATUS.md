# TRUSTPAY AI (M1 + M2) — Verification & Readiness Status (`STATUS.md`)

**Date:** 2026-11-29 · **Scope:** M1 (AI Platform, Agentic RAG, Memory, Eval) + M2 (Domain Assistants, Sales A2A, Media STT/OCR/QR, Next.js Web UI) · **Change Log:** [CHANGELOG.md](CHANGELOG.md)  
**Default Safe Mode:** `APP_ENV=development` · `PAYMENT_MODE=mock` · `ENABLE_LIVE_PAYMENTS=false` · `AI_PROVIDER_MODE=mock` · `STORAGE_BACKEND=memory` · `LANGSMITH_TRACING=false`

---

## 1. Environment-Separated Verification Summary

| Suite / Target | Environment | Status | Exact Measured Result |
|---|---|---|---|
| **Backend Unit & Integration (`pytest`)** | `mock` / `memory` | **PASS** | `.\scripts\trustpay.ps1 test` -> **98 passed** (`exit 0`, across 12 test files incl. `AI_PROVIDER_MODE=live` alias check) |
| **Backend Security & ACL Subset** | `mock` / `memory` | **PASS** | `.\scripts\trustpay.ps1 test-security` -> **49 passed** (`exit 0`) + M3 boundary & `.env` untracked verified |
| **Seed & Corpus Isolation Check** | `mock` / `memory` | **PASS** | `.\scripts\trustpay.ps1 seed` -> `worked_example_match=true`, `7` corpus docs / `9` chunks, Tenant A/B isolated, stale `v1` excluded |
| **2-Process Sales A2A Smoke (`a2a-sdk==1.3.1`)** | `mock` (2 OS processes) | **PASS** | `uv run --project services/ai python scripts/smoke/smoke_a2a.py` -> `two_process_verified=true`, SSRF & cross-tenant blocked, invalid token `401` |
| **5-Suite Offline Eval (`run_eval.py`)** | `mock` | **PASS** | `.\scripts\trustpay.ps1 eval` (`996.77 ms`): Routing **70/70 (100%)** (`dev=40/40`, `held_out=30/30`), RAG `hybrid_rerank` Recall@5=`1.0000` / MRR=`1.0000` / nDCG@5=`1.0000` (`0` ACL violations, `0` stale `v1` leaks), Voice/OCR/QR `100%` (`WER=0.0`, `CER=0.0`), Security/Grounding **15/15 (100%)** |
| **Concurrent HTTP Read Load** | `mock` (`uvicorn`) | **PASS** | `10` concurrent (`0` errors, `p50=57.99ms`, `p95=59.93ms`); `25` concurrent (`0` errors, `p50=15.16ms`, `p95=34.62ms`) (see [TEST_REPORT.md](docs/testing/TEST_REPORT.md)) |
| **Web TypeScript Typecheck** | `mock` | **PASS** | `cd apps/web; pnpm tsc --noEmit` -> `exit 0` |
| **Web Unit Tests (Vitest)** | `mock` (`jsdom`) | **PASS** | `cd apps/web; pnpm test -- --run` -> **1 file, 5 passed** |
| **Web Production Build (`next build`)** | `mock` | **PASS** | `cd apps/web; pnpm build` -> `exit 0` (`7/7` routes built cleanly) |
| **Live 3-Process Playwright E2E** | `mock` (`:8002` + `:8001` + `:3000`) | **PASS** | `pnpm exec playwright test` -> **6 passed (9.3s)** (`5/5` Desktop Chromium scenarios + `1/1` Mobile `390x844` responsive/focus check; `4` desktop-only scenarios skipped on `mobile` project) |
| **Live Docker / Postgres / Redis** | `hosted` / `sandbox` | **BLOCKED** | Docker Engine offline in host environment; `STORAGE_BACKEND=memory` & in-memory cache fallback verified instead |
| **Live DeepSeek / Gemini / Tavily / LangSmith** | `hosted` | **BLOCKED** | API keys intentionally unset in offline verification pass (`AI_PROVIDER_MODE=mock`) |
| **M3 Go AgentPay Guardian (`:8080`) & SePay Sandbox** | `sandbox` (`M3`) | **BLOCKED** | M3-owned binaries (`services/guardian/`) outside M1+M2 scope; `MockGuardianClient` (`MOCK_GUARDIAN_FIXTURE`) verified locally |

---

## 2. Per-Ticket Status Matrix (`PLAN.md v2.0`)

| Ticket | Owner | Status | Primary Evidence / Notes |
|---|---|---|---|
| **S00** | M1/M2 (M3 parts skipped) | **PASS (M1/M2)** | Contracts, schemas, `worked_example.json`, `.env.example`, specs, ADRs, [PLAN_AUDIT_M1_M2.md](docs/product/PLAN_AUDIT_M1_M2.md), [CHANGELOG.md](CHANGELOG.md). |
| **A01** | M1 | **PASS (`mock`)** | FastAPI core, `auth.py`, `money.py`, `redaction.py`, `AI_PROVIDER_MODE=live` alias (`test_core_and_llm.py`, `test_contracts_fixtures.py`). |
| **A02** | M1 | **PASS (`mock`) / BLOCKED (`live`)** | `DeepSeekAdapter` (`reasoning_content` strip), `GeminiAdapter` (`response_schema`, 768-dim), `MockLLMProvider`, `DEGRADED` fallback (`test_llm_adapters.py`). |
| **A03** | M1 | **PASS (`memory`) / BLOCKED (`docker`)** | SQL `0001`–`0099` + `seed.sql` + `MemoryRepository`/`PostgresRepository` + ingestion (`test_rag_ingestion_acl.py`, `seed_data.py`). |
| **A04** | M1 | **PASS (`mock`) / BLOCKED (`live`)** | Hybrid dense + dual VN FTS + RRF + rerank + PII-firewalled Tavily (`test_rag_hybrid_rerank_tavily.py`, `run_eval.py`). |
| **A05** | M1 | **PASS (`mock`)** | Bounded LangGraph `StateGraph`, `interrupt()`/`Command(resume=...)`, `RunManager` SSE cursor (`test_orchestrator_sse.py`, `run_eval.py` `70/70`). |
| **A06** | M1 | **PASS (`memory`) / BLOCKED (`redis`)** | `ToolRegistry` (no `PAYMENT_EXECUTE`), consent memory, `VersionedCache` Redis+fallback (`test_acl_memory_cache.py`). |
| **A07** | M1 | **PASS (2-process localhost)** | Official `a2a-sdk==1.3.1` client -> Sales `:8002`, SSRF allowlist, HMAC auth (`smoke_a2a.py`, `test_sales_a2a_two_process.py`). |
| **A08** | M1 | **PASS (`mock`) / BLOCKED (`langsmith`)** | `DeterministicValidator` + `RuntimeEvaluator` max-2 repair + 5-suite `run_eval.py` (`test_evaluation.py`, `test_evaluation_redaction.py`). |
| **A09** | M1 | **PASS (`MockGuardianClient`)** | Full 5-agent + A2A + Guardian seam integration (`test_e2e_integration_m1_m2.py`, Playwright Scenario 2). |
| **B01** | M2 | **PASS** | Next.js 15 App Router shell, persona auth/logout purge, node BFF proxy (`tsc`, `vitest`, `next build`). |
| **B02** | M2 | **PASS (`mock`)** | Shopping/Sales tools, `worked_example.json`, standalone `sales_a2a_server.py` `:8002` (`test_domain_agents_m2.py`, `smoke_a2a.py`). |
| **B03** | M2 | **PASS (`mock`)** | Finance deterministic VND/empty-ledger & Personal `Asia/Ho_Chi_Minh` + `paid_reminder` dedup (`test_domain_agents_m2.py`). |
| **B04** | M2 | **PASS (`MockGuardianClient`)** | Payment READ/PROPOSE tools + `GuardianClient` port with `provider_call_count == 0` invariants (`test_domain_agents_m2.py`). |
| **B05** | M2 | **PASS (`mock_stt`/`mock_ocr`/EMVCo QR)** | Magic-byte/EXIF/24h TTL (`410`), CRC-16/CCITT-FALSE VietQR, UI modals (`test_media_stt_ocr_qr.py`, Playwright Scenario 4). |
| **B06** | M2 | **PASS** | Unified Vietnamese chat, live SSE `AgentTimeline`, `CitationList`, 5 contextual domain cards (Playwright Scenarios 1, 2, 5). |
| **B07** | M2 | **PASS (`MockGuardianClient`)** | `/review/[proposalId]` (separate Approve vs Checkout, `T19` banner), `/audit` Revoke, `/settings` (Vitest + Playwright Scenarios 2, 3). |
| **B08** | M2 | **PASS (`mock`)** | Vitest `5 passed` + live 3-process Playwright E2E `6 passed` (`chromium` + `mobile` `390x844` + `Tab` focus). |
| **C01–C07** | M3 | **OUT OF SCOPE (M1+M2)** | Reserved strictly for Member 3 (`services/guardian/`, `services/protocol-adapter/`, `specs/003-agentpay/`, `0100+` migrations, Go/AP2/SePay/IBM AML). |
| **H01** | M1 lead | **OPEN / BLOCKED** | Hosted HTTPS deployment & external-network judge smoke pending real keys + M3 Guardian + host permissions. |
| **R01** | All | **OPEN** | Final contest submission package (ZIP, ≤1p A4 PDF, ≤10p slides, ≤3m real-app video) pending M3 integration & `H01`. |

---

## 2. Playwright Browser E2E Scenarios Verified (`apps/web/e2e/workspace.spec.ts`)

1. **Scenario 1 — Persona & Tenant A/B Isolation (`T05`):** Logged in as Tenant A (`demo-token-personal-a`), created opt-in memory and proposal, switched to Tenant B (`demo-token-personal-b`), verified memory cleared, catalog restricted to `SECRET-B-ITEM`, Tenant A proposal access returned `403`, and Finance panel switched to Tenant B (`5.000.000 ₫`).
2. **Scenario 2 — Full North-Star Flow:** Sent `"Tìm bàn phím dưới 1,5 triệu, xem tháng này tôi còn đủ ngân sách không, mua giúp tôi nếu phù hợp và nhắc tôi ngày giao"` -> verified live SSE timeline, 3 keyboard quotes (`KB-COMPACT-03` `915.000 ₫`, `KB-MECH-01` `1.230.000 ₫`, `KB-PRO-02` `1.510.000 ₫` `Vượt hạn mức GD`), Finance available `2.300.000 ₫`, `/review/[proposalId]` `0 lượt gọi` before approval -> `Xác nhận điều khoản` -> `Mở checkout (Mock)` (`CHECKOUT_PENDING`, `1 lượt gọi`, `T19` warning) -> `Sự kiện PAID` -> canonical receipt + automatic post-`PAID` reminder visible on Workspace.
3. **Scenario 3 — Over-Cap Deny & Authorization Revoke (`provider_call_count == 0`):** Created proposal for over-cap `KB-PRO-02` (`1.510.000 ₫`) -> verified `DENY` + `PER_TX_CAP_EXCEEDED`, checkout disabled, `0 lượt gọi`; approved separate `KB-COMPACT-03` proposal -> revoked via `/audit` (`Thu hồi quyền (Revoke)`) -> verified subsequent checkout blocked and `provider_call_count == 0`.
4. **Scenario 4 — OCR / VietQR Mismatch (`T06`):** Submitted `999.000 ₫` CRC-16 valid VietQR payload against expected `1.230.000 ₫` -> verified mismatch warning alert, `CRC-16: Hợp lệ`, editable fields, and zero auto-payment.
5. **Scenario 5 — Responsive & Keyboard Accessibility:** Verified zero horizontal overflow (`scrollWidth <= innerWidth + 1`) and `Tab` focus movement at `1280x800` Desktop and `390x844` Mobile (`chromium` + `mobile` projects).

---

## 3. M3 Ownership Boundary Confirmation

- Zero edits in `PLAN.md`, `TRUSTPAY_AI_MASTER_PROMPT_CODEX.md`, `services/guardian/`, `services/protocol-adapter/`, `specs/003-agentpay/`, `docs/architecture/ap2-profile.md`, `docs/security/PAYMENT_SECURITY.md`, `docs/data/AML_DATA_CARD.md`, or `supabase/migrations/0100+`.
- `.env` remains untracked in git (`git ls-files .env` empty).
