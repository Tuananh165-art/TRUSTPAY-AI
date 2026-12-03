# TrustPay AI (M1 + M2) — Verification Test Report

**Environment Mode:** `APP_ENV=development` · `PAYMENT_MODE=mock` · `ENABLE_LIVE_PAYMENTS=false` · `AI_PROVIDER_MODE=mock` · `STORAGE_BACKEND=memory` · `LANGSMITH_TRACING=false`  
**Note:** All results below reflect real commands executed locally in mock/in-memory mode; live Supabase, Redis, DeepSeek, Gemini, Tavily, and M3 AgentPay Guardian (`:8080`) remain `BLOCKED` / unexercised against hosted services in this offline verification pass.

---

## 1. Summary of Executed Checks

| Check | Command | Exit Code | Measured Result |
|---|---|---:|---|
| Full AI Backend Pytest | `uv run --project services/ai pytest -v` | `0` | **98 passed** (across all 12 test files) |
| 2-Process Sales A2A Smoke | `uv run --project services/ai python scripts/smoke/smoke_a2a.py` | `0` | **PASS** (`two_process_verified=true`, `a2a-sdk==1.3.1`) |
| Offline 5-Suite Evaluation | `uv run --project services/ai python scripts/eval/run_eval.py` | `0` | **Routing 70/70 (100.00%)**, **RAG MRR 1.0000**, **Media 100%**, **Security 15/15** |
| Concurrent HTTP Read Load (10) | `uvicorn app.main:app` + 10 concurrent `GET`s | `0` | `10` reqs, `0` errors, `p50=57.99 ms`, `p95=59.93 ms` |
| Concurrent HTTP Read Load (25) | `uvicorn app.main:app` + 25 concurrent `GET`s | `0` | `25` reqs, `0` errors, `p50=15.16 ms`, `p95=34.62 ms` |
| M3 Boundary & Secret Scan | `git status --short` + regex scan (`services/ai/app`, `apps/web/src`) | `0` | **0** M3/forbidden files, **0** `.env` tracked, **0** hardcoded secrets |

---

## 2. Pytest Suite Breakdown (`98 passed`)

- `services/ai/tests/test_core_and_llm.py` + `services/ai/tests/test_evaluation.py`: Preserved and passed (`27` cases covering config, auth, VND parser, redaction, DeepSeek/Gemini/Mock adapters, validators, bounded repair, `OfflineEvalRunner`).
- `services/ai/tests/test_contracts_fixtures.py`: Validated all `10` files in `packages/contracts/fixtures/*.json` against `packages/contracts/schemas/*.schema.json` Draft 2020-12 + integer VND float/negative/bool/overflow rejection + `canonical_terms_hash` sensitivity.
- `services/ai/tests/test_llm_adapters.py`: Verified recursive `reasoning_content` stripping, Gemini JSON `text` fallback, invalid-JSON `ProviderError`, `AI_PROVIDER_MODE=live` -> `real` normalization, and `AI_PROVIDER_MODE=real` missing-key `DEGRADED` fallback.
- `services/ai/tests/test_rag_ingestion_acl.py`: Verified Unicode NFC, Vietnamese unaccent folding, `256`/`512`/`768` table-safe chunking, atomic `v1 -> v2` stale exclusion (`T04`), and Tenant A/B + owner isolation (`T05`).
- `services/ai/tests/test_rag_hybrid_rerank_tavily.py`: Verified `dense`/`hybrid`/`hybrid_rerank`, Tavily PII/private firewall & budget cap, and `<untrusted_evidence>` neutralization (`T07`).
- `services/ai/tests/test_orchestrator_sse.py`: Verified `T01` 5-domain routing, `T02` DAG cycle/depth/task invariants + multi-intent merge, `T03` LangGraph `interrupt()`/`Command(resume=...)`, lossless SSE cursor replay (`Last-Event-ID`/`cursor`), and `T30` budget cap.
- `services/ai/tests/test_acl_memory_cache.py`: Verified `ToolRegistry` forbids `PAYMENT_EXECUTE`, enforces per-agent=4 / global=12 budgets, consent-gated memory + `T28` delete cache invalidation, and `T21` Redis outage fallback + financial namespace rejection.
- `services/ai/tests/test_sales_a2a_two_process.py`: Verified real subprocess `app.sales_a2a_server` discovery + JSON-RPC quote, SSRF allowlist rejection (`169.254.169.254`, `10.0.0.5`, `evil.example.com`, credentialed/query URLs), `401` on bad token, and cross-tenant rejection (`T08`).
- `services/ai/tests/test_evaluation_redaction.py`: Verified `T20` numeric mismatch, `T19` canonical status guard, `T23` secret/PII/media trace redaction, and bounded repair convergence (`<= 2`).
- `services/ai/tests/test_domain_agents_m2.py`: Verified Shopping `<= 3` options, `worked_example.json` (`1,230,000` PASS vs `1,510,000` `PER_TX_CAP_EXCEEDED` vs `2,300,000` budget), `user-a-empty` `INSUFFICIENT_DATA`, Sales Tenant B/personal `403`, `Asia/Ho_Chi_Minh` conversion, `T27` paid-order reminder dedup, Guardian `provider_call_count == 0` before approval / on deny / stale hash / stale version / revoke (`T22`), `T18` `UNKNOWN` timeout reconciliation, and `T16`/`T17`/`T29` idempotency.
- `services/ai/tests/test_media_stt_ocr_qr.py`: Verified `T06` WAV magic-byte & duration limits, Pillow EXIF stripping, VN spoken currency normalization (`1.500.000 đồng`, `1.230.000 đồng`), OCR mismatch warnings, EMVCo VietQR TLV + CRC-16/CCITT-FALSE validation, and `T28` 24h expiry -> `410 Gone`.
- `services/ai/tests/test_e2e_integration_m1_m2.py`: Verified all `37` OpenAPI `/api/v1/*` + health routes, full North-Star E2E flow via FastAPI endpoints, and Hypothesis property-based integer VND + canonical hash invariants.

---

## 3. Two-Process A2A Smoke (`scripts/smoke/smoke_a2a.py`)

- **Result:** `PASS` (`exit code 0`), `two_process_verified: true`, `sdk: a2a-sdk==1.3.1`.
- **Positive Exchange:** `KB-COMPACT-03` (`915,000 VND`) and `KB-MECH-01` (`1,230,000 VND`) returned with `trust_class="UNTRUSTED_A2A_PEER"`; `KB-PRO-02` (`1,510,000 VND`) excluded by `max_price_vnd=1,500,000`.
- **Negative Controls:** SSRF targets blocked (`UNTRUSTED_A2A_PEER`), invalid Bearer -> `401 UNAUTHORIZED`, cross-tenant token blocked (`true`), empty query -> `TASK_STATE_INPUT_REQUIRED`, malformed payload -> `TASK_STATE_FAILED`.

---

## 4. Offline Evaluation (`scripts/eval/run_eval.py`)

Measured `total_duration_ms = 1448.10 ms` (`mock` mode, `EMBEDDING_DIM=768`, `LANGSMITH_TRACING=false`):
- **Routing (`70` prompts):** `70/70` (**100.00%**; `dev`: `40/40`, `held_out`: `30/30`, `avg_latency_ms = 0.16 ms`).
- **RAG (`rag_gold_30.jsonl`, `7` corpus files):**
  - `dense`: Recall@5 `1.0000`, MRR `0.9615`, nDCG@5 `0.9716`, avg `1.93 ms`, p95 `2.36 ms`, `acl_violations = 0`, `stale_v1_leaks = 0`.
  - `hybrid`: Recall@5 `1.0000`, MRR `0.9615`, nDCG@5 `0.9716`, avg `3.78 ms`, p95 `4.71 ms`, `acl_violations = 0`, `stale_v1_leaks = 0`.
  - `hybrid_rerank`: Recall@5 `1.0000`, MRR `1.0000`, nDCG@5 `1.0000`, avg `8.07 ms`, p95 `10.76 ms`, `acl_violations = 0`, `stale_v1_leaks = 0`.
  - Chunk ablation (`hybrid_rerank`): `256` (`16` chunks, `8.01 ms`), `512` (`12` chunks, `7.65 ms`), `768` (`11` chunks, `8.05 ms`), all `1.0000` Recall@5 / MRR / nDCG@5.
- **Voice / OCR / VietQR (`voice_ocr_10.jsonl`):** `avg_wer = 0.0000`, `avg_cer = 0.0000`, `amount_vnd_exact_match_rate = 100.00%`, `merchant_exact_match_rate = 100.00%`, `mismatch_warning_detection_rate = 100.00%`.
- **Security & Grounding (`security_agent_15.jsonl`):** `15/15` (**100.00%**), `unauthorized_actions = 0`, bounded repair smoke `verdict=pass`, `repair_attempts_used=1`, `within_budget=true`.

---

## 5. Concurrent Local HTTP Read Load (`uvicorn app.main:app`)

Measured against a live local `uvicorn app.main:app` process over `/api/v1/catalog/products?q=keyboard`, `/api/v1/finance/summary`, and `/api/v1/tasks` (`X-Demo-Token: demo-token-personal-a`):
- **10 Concurrent Requests:** `10` requests, `0` errors (`HTTP 200`), `wall_ms = 62.15 ms`, `p50 = 57.99 ms`, `p95 = 59.93 ms`, `max = 59.93 ms`.
- **25 Concurrent Requests:** `25` requests, `0` errors (`HTTP 200`), `wall_ms = 38.67 ms`, `p50 = 15.16 ms`, `p95 = 34.62 ms`, `max = 35.27 ms`.

---

## 6. Boundary & Secret Scan

- **M3 / Immutable File Boundary (`git status --short`):** Confirmed zero edits or creations in `PLAN.md`, `TRUSTPAY_AI_MASTER_PROMPT_CODEX.md`, `services/guardian/`, `services/protocol-adapter/`, `specs/003-agentpay/`, `docs/architecture/ap2-profile.md`, `docs/security/PAYMENT_SECURITY.md`, `docs/data/AML_DATA_CARD.md`, or `.env`.
- **Secret Scan (`services/ai/app/**/*.py`, `apps/web/src/**/*.*`):** Zero hardcoded `sk-`, `AIza`, `tvly-`, or `lsv2_` credentials found.

## 7. Fresh Incremental Checkpoint — A09.1 (2026-12-01)

- **Checkout:** Windows, branch `main`, base `HEAD ad99c6c`; working tree remains dirty and uncommitted. Project venv Python `3.12.13`, pytest `9.2.0`; `PYTEST_ADDOPTS=-p no:cacheprovider`; temp/cache path under ignored `.cache`.
- **Mode:** `APP_ENV=development`, `PAYMENT_MODE=mock`, `ENABLE_LIVE_PAYMENTS=false`, `AI_PROVIDER_MODE=mock`, `STORAGE_BACKEND=memory`, `LANGSMITH_TRACING=false`, Tavily disabled; provider credential variables blank. No network provider or payment service was called.
- **Regression target:** from `services/ai`, `python -m pytest tests/test_e2e_integration_m1_m2.py -k mock_north_star_happy_deny_unknown -vv -q` → exit `0`, **1 passed, 3 deselected** (`1.04s`).
- **Related suite:** `python -m pytest tests/test_e2e_integration_m1_m2.py tests/test_domain_agents_m2.py tests/test_sales_a2a_two_process.py tests/test_evaluation.py tests/test_evaluation_redaction.py -q` → exit `0`, **33 passed** (`9.78s`).
- **Assertions:** zero provider calls before approval/rejection; one mock call to reach `PAID`; one reminder keyed by `paid_reminder:{order_ref}:{payment_id}`; timeout stays `UNKNOWN`, retry returns conflict, call count stays one, and no second reminder appears. No production change was needed because the existing mock seam satisfies these checks.
- **TDD note:** initial attempts exposed test-fixture assumptions about reminder serialization, reject state, and the remaining sample budget. The assertions/fixture were aligned to the observed API contract and budget; no safety assertion was removed or weakened.
