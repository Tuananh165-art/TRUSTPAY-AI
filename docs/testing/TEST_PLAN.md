# TrustPay AI (M1 + M2) — Verification Test Plan

**Scope:** Independent verification of M1 (`services/ai` core, LLM adapters, RAG, Orchestrator, Evaluation) and M2 (5 domain assistants, Sales A2A `:8002`, Media STT/OCR/QR, FastAPI endpoints, Guardian seam).  
**Environment Policy:** All local/CI runs execute in `APP_ENV=development`, `PAYMENT_MODE=mock`, `ENABLE_LIVE_PAYMENTS=false`, `AI_PROVIDER_MODE=mock`, `STORAGE_BACKEND=memory`, `LANGSMITH_TRACING=false`.

---

## 1. Test Layers & Suites (`services/ai/tests/`)

| Suite File | Focus Area | Key Assertions |
|---|---|---|
| `test_core_and_llm.py` | Core config, JWT/demo auth, money parser, DeepSeek/Gemini/Mock | Safe startup, header-only `RequestContext`, VN currency parsing, `validate_vnd` Hypothesis, mock/real/degraded LLM adapters |
| `test_evaluation.py` | DeterministicValidator, RuntimeEvaluator, OfflineEvalRunner | Citation/numeric/status/secret/injection blocks, `max_repairs=2` abstention, redacted trace, 5-suite offline eval |
| `test_contracts_fixtures.py` | `packages/contracts/schemas/` & `fixtures/` | Draft 2020-12 schema conformance for all 10 fixtures, float/negative/bool/overflow VND rejection, canonical hash sensitivity |
| `test_llm_adapters.py` | Provider safety & degraded fallback | Recursive `reasoning_content` stripping, Gemini JSON text fallback & invalid-JSON error, `AI_PROVIDER_MODE=real` missing-key `DEGRADED` fallback |
| `test_rag_ingestion_acl.py` | Corpus ingestion, chunking, versioning, ACL | Unicode NFC, VN unaccent folding, 256/512/768 table-safe chunking, atomic `v1 -> v2` stale exclusion (`T04`), Tenant A/B & owner isolation (`T05`) |
| `test_rag_hybrid_rerank_tavily.py` | Hybrid retrieval, reranking, Tavily, injection | `dense` / `hybrid` / `hybrid_rerank`, Tavily PII/private firewall & budget cap, `<untrusted_evidence>` neutralization (`T07`) |
| `test_orchestrator_sse.py` | LangGraph DAG & SSE streaming | `T01` 5-domain routing, `T02` DAG merge & cycle/depth/task guards, `T03` `interrupt()`/`Command(resume=...)`, lossless SSE cursor replay, `T30` budget cap |
| `test_acl_memory_cache.py` | ToolRegistry, MemoryService, VersionedCache | `PAYMENT_EXECUTE` forbidden, per-agent=4 / global=12 budgets, consent-gated memory & `T28` cache invalidation, `T21` Redis outage fallback |
| `test_sales_a2a_two_process.py` | Real 2-process A2A exchange | Subprocess `app.sales_a2a_server` discovery & JSON-RPC quote, SSRF allowlist rejection, invalid token `401`, cross-tenant denial (`T08`) |
| `test_evaluation_redaction.py` | Runtime grounding & trace privacy | `T20` numeric mismatch, `T19` status guard, `T23` secret/PII/media redaction, bounded repair convergence <= 2 |
| `test_domain_agents_m2.py` | M2 assistants & MockGuardian seam | Shopping `<=3` options, `worked_example.json` 1.23M vs 1.51M cap vs 2.3M budget, `empty_ledger`, Sales 403, `Asia/Ho_Chi_Minh`, `T27` reminder dedup, `provider_call_count == 0` before approval/on deny/stale/revoke, `T18` `UNKNOWN` reconcile, `T16`/`T17`/`T29` idempotency |
| `test_media_stt_ocr_qr.py` | Audio/Image validation, STT/OCR/VietQR | `T06` WAV magic-bytes & duration, EXIF stripping, VN spoken currency normalization, OCR mismatch warnings, EMVCo VietQR TLV + CRC-16/CCITT-FALSE, `T28` 24h expiry -> `410` |
| `test_e2e_integration_m1_m2.py` | End-to-end HTTP API & Hypothesis | All 37 OpenAPI routes, full North-Star chat -> proposal -> approve -> checkout -> `PAID` -> reminder -> audit flow, Hypothesis VND & hash invariants |

---

## 2. Mandatory Runtime & Boundary Verification Commands

1. `uv run --project services/ai pytest -v`
2. `uv run --project services/ai python scripts/smoke/smoke_a2a.py`
3. `uv run --project services/ai python scripts/eval/run_eval.py`
4. Concurrent read load test (10 and 25 concurrent HTTP requests against live `uvicorn app.main:app`) measuring p50/p95 latency and `0` errors.
5. Boundary & secret checks: `git status --short` confirming zero M3 files modified/created and zero `.env` tracked, plus regex secret scan across `services/ai/app/` and `apps/web/src/`.
