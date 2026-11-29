# Multi-Agent Orchestration Design (`AGENT_WORKFLOW.md`)

**Version:** 1.0 · **Date:** 2026-11-28 · **Owner:** M1 (`A05`, `A07`, `A08`, `A09`)  
**Implementation Targets:** `services/ai/app/graphs/`, `services/ai/app/agents/`, `services/ai/app/evaluation/`

---

## 1. Orchestrator State & Reducers

Every LangGraph run uses a strictly typed `GraphState` scoped to server-derived `RequestContext`:

| Field | Type / Reducer | Security & Replay Invariant |
|---|---|---|
| `request_context` | `RequestContext` (immutable) | Derived from auth header (`request_id`, `tenant_id`, `user_id`, `session_id`, `role`, `locale`). Never modifiable by LLM nodes. |
| `normalized_input` | `NormalizedInput` | Cleaned NFC text, resolved `media_asset_ids` (verified owned & non-expired), deterministic VN money constraints (`max_budget_vnd`). |
| `plan_steps` | `list[PlanStep]` | Acyclic DAG validated by Pydantic (`max 5` domain tasks, `depth <= 2`). |
| `agent_results_by_step` | `dict[str, AgentResult]` (keyed merge reducer) | Parallel branches write solely to their own `step_id` key—zero overwrite races. |
| `evidence_by_id` | `dict[str, EvidenceRef]` (keyed merge reducer) | Every retrieved chunk, quote, or ledger snapshot registers a unique `EvidenceRef`. |
| `budget` | `ExecutionBudget` | Tracks `tool_calls_used <= 12`, `per_agent_calls <= 4`, `tavily_calls <= 2`, `repair_attempts <= 2`. |
| `proposal_ids` / `clarification` | `list[str]` / `ClarificationPrompt?` | Draft IDs only; `clarification` triggers LangGraph `interrupt()`. |

---

## 2. Bounded DAG Execution Flow

```mermaid
flowchart TD
    Start["Authenticated POST /chat/runs"] --> Norm["Normalize NFC + Deterministic VN Money Parser"]
    Norm --> Route["Gemini Advisory Router (or MockRouter)"]
    Route --> Validate["Server Pydantic + DAG + Slot Validator"]
    Validate -->|"Missing critical slot"| Clarify["LangGraph interrupt() -> SSE clarification.required"]
    Clarify -->|"POST /clarifications (auth checked)"| Validate
    Validate -->|"Valid DAG (depth <= 2, tasks <= 5)"| ParallelRead["Parallel Read Branches: Shopping/Sales A2A, Finance, RAG"]
    ParallelRead --> Merge["Deterministic Keyed Reducer Merge"]
    Merge --> SeqDraft["Sequential Proposal & Drafts: Payment Proposal, Personal Task Draft"]
    SeqDraft --> Gen["DeepSeek Response Synthesis (reasoning stripped)"]
    Gen --> Eval["Deterministic Validator + Gemini Judge"]
    Eval -->|"Repairable & attempts < 2"| Gen
    Eval -->|"Budget exhausted or failed"| Degrade["Safe Partial / Abstain (DEGRADED)"]
    Eval -->|"Pass"| Complete["SSE evaluation.completed -> run.completed"]
```

---

## 3. Five Domain Assistants & Action Classes

| Assistant | Allowed Action Classes | Tool Allowlist (`ToolRegistry`) |
|---|---|---|
| **Shopping (`M2`)** | `READ`, `PROPOSE` | `search_catalog`, `get_product`, `compare_quotes`, `web_search` (Tavily), `draft_cart` |
| **Sales (`M2`, Local + A2A `:8002`)** | `READ`, `PROPOSE`, `CONFIRMED_WRITE` (via HTTP endpoint only) | `search_merchant_kb`, `get_inventory`, `draft_order`, `draft_customer_reply`, A2A `merchant_catalog_quote` |
| **Finance (`M2` read / `M3` ledger)** | `READ`, `PROPOSE` | `get_ledger_summary`, `get_budget`, `calculate_affordability`, `categorize_expense`, `draft_budget` |
| **Personal (`M2`)** | `READ`, `PROPOSE`, `CONFIRMED_WRITE` (via HTTP endpoint / `PAID` consumer) | `list_tasks`, `draft_task`, `create_task` (confirmed), `list_reminders` |
| **Payment (`M2` + `M3` seam)** | `READ`, `PROPOSE` | `list_orders`, `draft_payment`, `request_guardian_review`, `get_payment_status` |

> [!CAUTION]
> `PAYMENT_EXECUTE` does **not** exist inside `services/ai`'s `ToolRegistry`. Only `AgentPay Guardian` (`M3`) can execute checkout after trusted UI confirmation.

---

## 4. Interrupt, Replay Safety & Monotonic SSE Cursor

1. **Replay-Safe Side Effects:** LangGraph checkpoints persist node state at step boundaries (`MemorySaver` or `PostgresSaver`). Because resuming an `interrupt()` may re-enter a node, LLM/graph nodes ONLY perform idempotent reads or construct **drafts** (`draft_order`, `draft_task`, `draft_payment`). Committing mutations occurs exclusively in authenticated REST endpoints (`POST /orders/{id}/confirm`, `POST /tasks/{id}/confirm`, `POST /guardian/proposals/{id}/approve`) with `Idempotency-Key` + `expected_version`.
2. **Monotonic SSE Cursor (`RunManager`):**
   - Each run maintains an ordered in-memory/persisted buffer of `SSEEvent` objects with monotonically increasing `seq` (`1, 2, 3...`) and deterministic `event_id`.
   - Reconnecting clients send `Last-Event-ID: <seq>` (or `?cursor=<seq>`); `RunManager` replays missed frames (`seq > cursor`) and switches smoothly to live updates.
   - Clients deduplicate by `event_id` and resync via `GET /api/v1/chat/runs/{id}` if a run already finished.
3. **Graceful Degradation (`T30`):** When DeepSeek/Gemini times out or `tool_calls_used == 12`, the orchestrator halts further LLM/tool calls, emits a structured `agent_results` summary using verified facts already collected, and marks `run_mode = DEGRADED`.
