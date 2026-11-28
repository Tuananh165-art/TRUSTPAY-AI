# Task Breakdown `001-workspace` (M1 + M2: A01–A09 & B01–B08)

**Status:** Completed (M1 + M2 Local/Mock Verified; Hosted/Live APIs & M3 `C01–C07` Out-of-Scope/Blocked) · **Sprint:** 29/11–03/12/2026 (GMT+7)  
**Cross-Lane Seam:** Tasks `C01–C07` belong to M3 (`AgentPay Guardian`); `A09` & `B07` bind via `GuardianClient` port (`MockGuardianClient` verified locally, `HttpGuardianClient` ready for M3 `:8080`). Full change & bugfix notes in [CHANGELOG.md](../../CHANGELOG.md).

---

## 1. M1 Tasks (`A01–A09` — AI Platform, RAG, Orchestration, Eval)

> Note: `A03`, `A04`, `A06`, and `A08` are also detailed in [specs/002-rag/tasks.md](../002-rag/tasks.md).

| ID | Status | Owner | Deps | Est. | Deliverable, Actual Files, Verification & Rollback | Test IDs |
|---|---|---|---|---|---|---|
| **A01** | `[x]` DONE | M1 | `S00` | 2h | FastAPI scaffold (`services/ai/app/core/{config,auth,contracts,errors,redaction,money,telemetry}.py`), `ENABLE_LIVE_PAYMENTS=true` `RuntimeError`, header-only `RequestContext`, Pydantic contracts, VND parser. **Verify:** `pytest tests/test_core_and_llm.py tests/test_contracts_fixtures.py`. **Rollback:** revert `app/core/`. | `T05`, `T23`, `T25` |
| **A02** | `[x]` DONE | M1 | `A01` | 3h | `app/llm/{base,deepseek,gemini,mock_providers,factory}.py` (`reasoning_content` strip, `response_schema`, `gemini-embedding-001` 768-dim, `AI_PROVIDER_MODE=live->real` alias, `DEGRADED` fallback). **Verify:** `pytest tests/test_llm_adapters.py`. **Rollback:** toggle `AI_PROVIDER_MODE=mock`. | `T23`, `T30` |
| **A03** | `[x]` DONE | M1 | `A01` | 4h | `supabase/migrations/{0001,0002,0050,0099}_*.sql`, `seed.sql`, `app/storage/{base,memory_repo,postgres_repo}.py`, `app/rag/ingestion.py`. **Verify:** `.\scripts\trustpay.ps1 seed` & `pytest tests/test_rag_ingestion_acl.py`. **Rollback:** `STORAGE_BACKEND=memory` / drop `0001–0099`. | `T04`, `T05`, `T25` |
| **A04** | `[x]` DONE | M1 | `A03` | 4h | `app/rag/{retrieval,reranker,tavily_tool,pipeline}.py` (dense + dual FTS + RRF + rerank + PII-firewalled Tavily + `<untrusted_evidence>`). **Verify:** `run_eval.py` (Recall@5/MRR/nDCG@5 `1.0000`) & `pytest tests/test_rag_hybrid_rerank_tavily.py`. **Rollback:** `allow_web_fallback=False`. | `T04`, `T07` |
| **A05** | `[x]` DONE | M1 | `A01`, `A02` | 5h | `app/graphs/{state,router,subgraphs,orchestrator,runner}.py` (`StateGraph`, `MemorySaver`, `interrupt()`/`Command(resume=...)`, `RunManager` SSE cursor replay). **Verify:** `pytest tests/test_orchestrator_sse.py` & `run_eval.py` (`70/70` routing). **Rollback:** revert `app/graphs/`. | `T01`, `T02`, `T03`, `T30` |
| **A06** | `[x]` DONE | M1 | `A04`, `A05` | 3h | `app/tools/registry.py` (forbids `PAYMENT_EXECUTE`, 4/12 budget), `app/memory/service.py` (consent + delete), `app/storage/cache.py` (`VersionedCache` Redis + memory fallback). **Verify:** `pytest tests/test_acl_memory_cache.py`. **Rollback:** Redis down degrades cleanly. | `T05`, `T21`, `T28` |
| **A07** | `[x]` DONE | M1 | `A05`, `B02` | 3h | `app/clients/sales_a2a_client.py` + `app/a2a/auth.py` (`a2a-sdk==1.3.1`, SSRF allowlist, HMAC token). **Verify:** `python scripts/smoke/smoke_a2a.py` & `pytest tests/test_sales_a2a_two_process.py`. **Rollback:** fallback to local `shopping_tools`. | `T08` |
| **A08** | `[x]` DONE | M1 | `A04`, `A05` | 4h | `app/evaluation/{validators,judge,langsmith_eval}.py` + `data/eval/*.jsonl` + `scripts/eval/run_eval.py`. **Verify:** `.\scripts\trustpay.ps1 eval` & `pytest tests/test_evaluation.py tests/test_evaluation_redaction.py`. **Rollback:** `LANGSMITH_TRACING=false`. | `T04`, `T20`, `T23` |
| **A09** | `[x]` DONE (Mock Seam) | M1 | `A06`–`A08`, `B04`, `C04` seam | 3h | `app/main.py` + `app/api/routes_*.py` + `GuardianClient` (`MockGuardianClient` active; `HttpGuardianClient` ready for M3 `:8080`). **Verify:** `pytest tests/test_e2e_integration_m1_m2.py` & Playwright North-Star E2E. **Rollback:** `PAYMENT_MODE=mock`. | `T01`, `T02`, `T09`–`T15`, `T27` |

---

## 2. M2 Tasks (`B01–B08` — Domain Assistants, Sales A2A, Media, Web UI)

| ID | Status | Owner | Deps | Est. | Deliverable, Actual Files, Verification & Rollback | Test IDs |
|---|---|---|---|---|---|---|
| **B01** | `[x]` DONE | M2 | `S00` | 3h | `apps/web/src/app/{layout,page,login}` + `api/v1/[...path]/route.ts` + `lib/{api-client,auth-context,format}.ts` + `components/layout/`. **Verify:** `tsc --noEmit`, `vitest`, `next build`. **Rollback:** revert `apps/web/`. | `T05`, `T25` |
| **B02** | `[x]` DONE | M2 | `S00`, `A01` | 5h | `app/tools/{shopping_tools,sales_tools}.py`, `app/api/routes_commerce.py`, standalone **Sales A2A Server** (`app/sales_a2a_server.py` + `app/a2a/sales_executor.py` on `:8002`). **Verify:** `smoke_a2a.py` & `pytest tests/test_domain_agents_m2.py`. **Rollback:** stop `:8002`. | `T01`, `T05`, `T08`, `T15` |
| **B03** | `[x]` DONE | M2 | `S00`, `A01` | 4h | `app/tools/{personal_tools,finance_tools}.py`, `app/api/routes_personal_finance.py` (`worked_example.json`, `user-a-empty`, `Asia/Ho_Chi_Minh`, `paid_reminder` dedup). **Verify:** `pytest tests/test_domain_agents_m2.py`. **Rollback:** revert `personal_tools.py`/`finance_tools.py`. | `T01`, `T02`, `T15`, `T27` |
| **B04** | `[x]` DONE | M2 | `A01`, `S00` | 2h | `app/tools/payment_tools.py`, `app/clients/guardian_client.py`, `app/api/routes_guardian_proxy.py` (`MOCK_GUARDIAN_FIXTURE`, `provider_call_count == 0` guard). **Verify:** `pytest tests/test_domain_agents_m2.py`. **Rollback:** `PAYMENT_MODE=mock`. | `T07`, `T09`, `T19` |
| **B05** | `[x]` DONE | M2 | `B01` | 4h | `app/media/{validators,stt,ocr,qr}.py` (`CRC-16/CCITT-FALSE`, EXIF strip, 24h TTL), `routes_media.py`, Web `{VoiceRecorderModal,OcrQrUploadModal}.tsx`. **Verify:** `pytest tests/test_media_stt_ocr_qr.py` & Playwright Scenario 4. **Rollback:** `AI_PROVIDER_MODE=mock`. | `T06`, `T28` |
| **B06** | `[x]` DONE | M2 | `B01`–`B04` | 4h | `components/chat/{ChatWorkspace,AgentTimeline,CitationList}.tsx` + `components/cards/{ShoppingCards,FinancePanel,PersonalPanel,SalesPanel,PaymentProposalCard}.tsx`. **Verify:** Playwright Scenarios 1, 2, 5. **Rollback:** revert `components/{chat,cards}/`. | `T01`, `T03`, `T04`, `T30` |
| **B07** | `[x]` DONE | M2 | `B06`, `C02` seam | 3h | `components/review/{PaymentReviewView,GuardianAuditView}.tsx`, `app/{review/[proposalId],audit,settings}/page.tsx`. **Verify:** Vitest `workspace.test.tsx` & Playwright Scenarios 2, 3. **Rollback:** revert `components/review/`. | `T11`, `T14`, `T19`, `T22`, `T28` |
| **B08** | `[x]` DONE | M2 | `B05`, `B07`, `A09` | 3h | `apps/web/__tests__/workspace.test.tsx`, `apps/web/e2e/workspace.spec.ts`, `scripts/trustpay.ps1`. **Verify:** `pnpm test -- --run` (5 passed) & `pnpm exec playwright test` (6 passed). **Rollback:** rerun `trustpay.ps1 down`. | `T05`, `T06`, `T14`, `T19`, `T25` |
