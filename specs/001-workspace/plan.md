# Implementation Plan `001-workspace` (M1 + M2)

**Status:** Implemented (Mock/Local Verified) · **Date:** 2026-11-28 (Synced 2026-11-29) · **Branch Target:** M1 + M2 Modular Monolith + Sales A2A + Next.js Web

---

## 1. Module Architecture Inside `services/ai`

```text
services/ai/
  app/
    main.py                 # FastAPI app (:8001) + CORS + /api/v1 routers + startup checks
    sales_a2a_server.py     # Standalone Process 2 (:8002) using a2a-sdk (`merchant_catalog_quote`)
    core/                   # config, auth (RequestContext), contracts, errors, redaction, money, telemetry
    storage/                # RepositoryPort, MemoryRepository, PostgresRepository, VersionedCache
    llm/                    # TextGenerationAdapter, DecisionRouterAdapter, EmbeddingAdapter, JudgeAdapter, MockLLMProvider
    rag/                    # ingestion, chunking, retrieval (dense + dual FTS + RRF), reranker, tavily_tool, pipeline
    memory/                 # service.py (consent-gated user memory + cache invalidation)
    tools/
      registry.py           # Allowlisted ToolRegistry (READ/PROPOSE/CONFIRMED_WRITE; forbids PAYMENT_EXECUTE)
      shopping_tools.py     # search_catalog, get_product, compare_quotes, draft_cart
      finance_tools.py      # get_ledger_summary, get_budget, calculate_affordability, categorize_expense, draft_budget
      personal_tools.py     # list_tasks, draft_task, confirm_task, list_reminders, create_paid_order_reminder
      payment_tools.py      # list_orders, draft_payment_proposal, request_guardian_review, get_payment_status
      sales_tools.py        # search_merchant_kb, get_inventory, draft_order, confirm_order, draft_customer_reply
    clients/
      sales_a2a_client.py   # Official A2A SDK client + peer auth + SSRF allowlist + timeout/cancel fallback
      guardian_client.py    # GuardianClient port + MockGuardianClient + HttpGuardianClient
    a2a/
      auth.py               # HMAC-SHA256 service tokens + A2A_TRUSTED_PEERS allowlist
      sales_executor.py     # a2a-sdk AgentExecutor for merchant_catalog_quote
    graphs/
      state.py              # Typed OrchestratorState + keyed reducers (agent_results_by_step, evidence_by_id)
      router.py             # VN normalizer + Gemini/Mock advisory router + Pydantic/DAG/slot validator
      subgraphs.py          # DomainStepExecutor for 5 domain agents + RAG
      orchestrator.py       # Bounded LangGraph StateGraph + interrupt() clarification + evaluation repair loop
      runner.py             # Decoupled RunManager emitting monotonic-cursor SSE events
    media/
      validators.py         # Magic bytes, MIME allowlist, size & audio duration checks, EXIF strip, 24h TTL
      stt.py                # faster-whisper local CPU wrapper + deterministic mock_stt fallback
      ocr.py                # PaddleOCR + deterministic VN invoice extractor + mismatch flags
      qr.py                 # EMVCo VietQR TLV parser + CRC-16/CCITT-FALSE verifier
    evaluation/
      validators.py         # Deterministic schema, EvidenceRef ID, VND numeric & status checks
      judge.py              # Gemini evaluation agent + bounded 2-pass repair
      langsmith_eval.py     # Redacted trace builder + 5-suite offline eval runner
```

---

## 2. Key Technical Decisions

1. **Monotonic SSE Cursor (`RunManager`):** Every run assigns sequential integer `seq` (`1, 2, ...`) and unique `event_id` to emitted events (`run.started`, `agent.started`, `agent.completed`, `evidence.ready`, `clarification.required`, `proposal.ready`, `approval.required`, `payment.pending`, `payment.paid`, `payment.denied`, `evaluation.completed`, `run.completed`, `run.failed`). Reconnecting with `Last-Event-ID` or `?cursor=N` replays buffered events with `seq > N` before streaming live events; `GET /api/v1/chat/runs/{id}` provides canonical fallback.
2. **LangGraph Interrupt & Replay Safety:** Graph nodes that require clarification call `langgraph.types.interrupt(...)` and resume via `Command(resume=...)` only after `POST /api/v1/chat/runs/{id}/clarifications` validates `RequestContext` ownership. No DB mutation (`orders`, `tasks`, `payments`) occurs inside an LLM-driven node—only typed drafts are returned until an authenticated confirmation endpoint or verified `PAID` webhook consumer executes idempotently.
3. **Two-Process A2A Sales Exchange (`8001` -> `8002`):** `services/ai` runs on `:8001`; `python -m app.sales_a2a_server` runs on `:8002`. Both share `app.core` and `app.storage` contracts while authenticating over HTTP via signed `A2A_SHARED_SECRET` / Bearer service token and strict `A2A_TRUSTED_PEERS` allowlist (`T08`).
4. **Next.js BFF & Client (`apps/web`):** Next.js App Router (`:3000`) proxies `/api/v1/*` calls cleanly to FastAPI (`:8001`) and Guardian (`:8080` when live, or `:8001/api/v1/guardian/*` mock routes in local mode), ensuring browser clients never hold backend service secrets.
