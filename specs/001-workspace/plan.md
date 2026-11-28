# Implementation Plan `001-workspace` (M1 + M2)

**Status:** Active · **Date:** 2026-11-28 · **Branch Target:** M1 + M2 Modular Monolith + Sales A2A + Next.js Web

---

## 1. Module Architecture Inside `services/ai`

```text
services/ai/
  app/
    main.py                 # FastAPI app (:8001) + CORS + /api/v1 routers + startup checks
    core/                   # config, auth (RequestContext), contracts, errors, redaction, money, telemetry
    storage/                # RepositoryPort, MemoryRepository, PostgresRepository, VersionedCache
    llm/                    # TextGenerationAdapter, DecisionRouterAdapter, EmbeddingAdapter, JudgeAdapter, MockLLMProvider
    rag/                    # ingestion, chunker, retriever (dense + dual FTS + RRF), reranker, tavily, memory_service
    agents/
      shopping.py           # search_catalog, compare_quotes, web_search, draft_cart
      finance.py            # get_ledger_summary, get_budget, calculate_affordability, categorize_expense
      personal.py           # list_tasks, draft_task, create_task, list_reminders, post-PAID reminder hook
      payment.py            # list_orders, draft_payment, request_guardian_review, get_payment_status
      sales.py              # search_merchant_kb, get_inventory, draft_order, draft_customer_reply
    graphs/
      state.py              # Typed GraphState + keyed reducers (agent_results_by_step, evidence_by_id)
      router.py             # Gemini advisory router + deterministic Pydantic/DAG/slot validator
      orchestrator.py       # Bounded LangGraph StateGraph + interrupt() clarification + RunManager SSE
    a2a/
      sales_server.py       # Standalone Process 2 (:8002) using a2a-sdk (`merchant_catalog_quote`)
      sales_client.py       # Official A2A SDK client + peer auth + timeout/cancel/degraded fallback
      guardian_client.py    # GuardianClient port + MockGuardianClient + HttpGuardianClient
    media/
      validators.py         # Magic bytes, MIME allowlist, size & audio duration checks
      stt.py                # faster-whisper local CPU wrapper + graceful degraded fallback
      ocr_qr.py             # PaddleOCR + OpenCV + QR decoder + field/confidence extractor
    evaluation/
      validators.py         # Deterministic schema, EvidenceRef ID, VND numeric & status checks
      judge.py              # Gemini evaluation agent + bounded 2-pass repair
      offline_eval.py       # Held-out suite runner + redacted LangSmith dataset export
```

---

## 2. Key Technical Decisions

1. **Monotonic SSE Cursor (`RunManager`):** Every run assigns sequential integer `seq` (`1, 2, ...`) and unique `event_id` to emitted events (`run.started`, `agent.started`, `agent.completed`, `evidence.ready`, `clarification.required`, `proposal.ready`, `approval.required`, `payment.pending`, `payment.paid`, `payment.denied`, `evaluation.completed`, `run.completed`, `run.failed`). Reconnecting with `Last-Event-ID` or `?cursor=N` replays buffered events with `seq > N` before streaming live events; `GET /api/v1/chat/runs/{id}` provides canonical fallback.
2. **LangGraph Interrupt & Replay Safety:** Graph nodes that require clarification call `langgraph.types.interrupt(...)` and resume via `Command(resume=...)` only after `POST /api/v1/chat/runs/{id}/clarifications` validates `RequestContext` ownership. No DB mutation (`orders`, `tasks`, `payments`) occurs inside an LLM-driven node—only typed drafts are returned until an authenticated confirmation endpoint or verified `PAID` webhook consumer executes idempotently.
3. **Two-Process A2A Sales Exchange (`8001` -> `8002`):** `services/ai` runs on `:8001`; `python -m app.a2a.sales_server` runs on `:8002`. Both share `app.core` and `app.storage` contracts while authenticating over HTTP via signed `A2A_SHARED_SECRET` / Bearer service token and strict `A2A_TRUSTED_PEERS` allowlist (`T08`).
4. **Next.js BFF & Client (`apps/web`):** Next.js App Router (`:3000`) proxies `/api/v1/*` calls cleanly to FastAPI (`:8001`) and Guardian (`:8080` when live, or `:8001/api/v1/guardian/*` mock routes in local mode), ensuring browser clients never hold backend service secrets.
