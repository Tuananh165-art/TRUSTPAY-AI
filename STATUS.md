# TRUSTPAY AI (M1 + M2) — Verification & Readiness Status (`STATUS.md`)

**Date:** 2026-11-28 · **Scope:** M1 (AI Platform, Agentic RAG, Memory, Eval) + M2 (Domain Assistants, Sales A2A, Media STT/OCR/QR, Next.js Web UI)  
**Default Safe Mode:** `APP_ENV=development` · `PAYMENT_MODE=mock` · `ENABLE_LIVE_PAYMENTS=false` · `AI_PROVIDER_MODE=mock` · `STORAGE_BACKEND=memory` · `LANGSMITH_TRACING=false`

---

## 1. Environment-Separated Verification Summary

| Suite / Target | Environment | Status | Exact Measured Result |
|---|---|---|---|
| **Backend Unit & Integration (`pytest`)** | `mock` / `memory` | **PASS** | `.\scripts\trustpay.ps1 test` -> **97 passed in 8.97s** (`exit 0`, across 12 test files) |
| **Backend Security & ACL Subset** | `mock` / `memory` | **PASS** | `.\scripts\trustpay.ps1 test-security` -> **49 passed in 2.36s** (`exit 0`) + M3 boundary & `.env` untracked verified |
| **Seed & Corpus Isolation Check** | `mock` / `memory` | **PASS** | `.\scripts\trustpay.ps1 seed` -> `worked_example_match=true`, `7` corpus docs / `9` chunks, Tenant A/B isolated, stale `v1` excluded |
| **2-Process Sales A2A Smoke (`a2a-sdk==1.3.1`)** | `mock` (2 OS processes) | **PASS** | `uv run --project services/ai python scripts/smoke/smoke_a2a.py` -> `two_process_verified=true`, SSRF & cross-tenant blocked, invalid token `401` |
| **5-Suite Offline Eval (`run_eval.py`)** | `mock` | **PASS** | `.\scripts\trustpay.ps1 eval` (`996.77 ms`): Routing **70/70 (100%)** (`dev=40/40`, `held_out=30/30`), RAG `hybrid_rerank` Recall@5=`1.0000` / MRR=`1.0000` / nDCG@5=`1.0000` (`0` ACL violations, `0` stale `v1` leaks), Voice/OCR/QR `100%` (`WER=0.0`, `CER=0.0`), Security/Grounding **15/15 (100%)** |
| **Concurrent HTTP Read Load** | `mock` (`uvicorn`) | **PASS** | `10` concurrent (`0` errors, `p50=57.99ms`, `p95=59.93ms`); `25` concurrent (`0` errors, `p50=15.16ms`, `p95=34.62ms`) (see [TEST_REPORT.md](docs/testing/TEST_REPORT.md)) |
| **Web TypeScript Typecheck** | `mock` | **PASS** | `cd apps/web; pnpm tsc --noEmit` -> `exit 0` |
| **Web Unit Tests (Vitest)** | `mock` (`jsdom`) | **PASS** | `cd apps/web; pnpm test -- --run` -> **1 file, 5 passed in 3.07s** |
| **Web Production Build (`next build`)** | `mock` | **PASS** | `cd apps/web; pnpm build` -> `exit 0` (`7/7` routes built cleanly) |
| **Live 3-Process Playwright E2E** | `mock` (`:8002` + `:8001` + `:3000`) | **PASS** | `pnpm exec playwright test` -> **6 passed (9.3s)** (`5/5` Desktop Chromium scenarios + `1/1` Mobile `390x844` responsive/focus check; `4` desktop-only scenarios skipped on `mobile` project) |
| **Live Docker / Postgres / Redis** | `hosted` / `sandbox` | **BLOCKED** | Docker Engine offline in host environment; `STORAGE_BACKEND=memory` & in-memory cache fallback verified instead |
| **Live DeepSeek / Gemini / Tavily / LangSmith** | `hosted` | **BLOCKED** | API keys intentionally unset in offline verification pass (`AI_PROVIDER_MODE=mock`) |
| **M3 Go AgentPay Guardian (`:8080`) & SePay Sandbox** | `sandbox` (`M3`) | **BLOCKED** | M3-owned binaries (`services/guardian/`) outside M1+M2 scope; `MockGuardianClient` (`MOCK_GUARDIAN_FIXTURE`) verified locally |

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
