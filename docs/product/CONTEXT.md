# Domain Context & Ubiquitous Language (`CONTEXT.md`)

**Version:** 1.0 · **Date:** 2026-11-28 · **Scope:** M1 + M2 Shared Vocabulary & Bounded Contexts  
**Cross-Reference:** Financial & AP2 enforcement terms align with `PLAN.md v2.0` §2.3 & §7 (`M3` retains canonical payment authority).

---

## 1. Bounded Context Map

TRUSTPAY AI divides cleanly into **5 logical Bounded Contexts** across M1, M2, and the M3 boundary:

```mermaid
flowchart LR
    C1["Identity & Workspace Context (M1)"] --> C2["Orchestration & Eval Context (M1)"]
    C2 --> C3["Knowledge & Memory Context (M1)"]
    C2 --> C4["Domain Commerce, Ops & Media Context (M2)"]
    C4 <-->|"A2A Protocol"| C4S["Remote Sales Context (M2 Process 2)"]
    C4 -->|"GuardianClient Port"| C5["AgentPay Guardian Context (M3 Boundary)"]
    C2 -->|"GuardianClient Port"| C5
```

| Bounded Context | Owner | Core Responsibilities | Authoritative Data |
|---|---|---|---|
| **1. Identity & Workspace** | M1 | Auth token verification (`RequestContext`), tenant/role derivation, conversation threads, SSE run streaming. | `tenants`, `profiles`, `memberships`, `conversations`, `messages`, `agent_runs` |
| **2. Orchestration & Eval** | M1 | Gemini intent routing, bounded DAG validation, LangGraph state/checkpoints, DeepSeek response/proposal generation, deterministic + Gemini judge validation, redacted telemetry. | `checkpoints`, `agent_steps`, runtime `RunManager` |
| **3. Knowledge & Memory (RAG)** | M1 | Document ingestion, NFC + chunking, pgvector + dual Vietnamese FTS (`simple` + `unaccent`), RRF + rerank, Tavily public fallback, consented `user_memories`, `VersionedCache`. | `knowledge_documents`, `knowledge_chunks`, `user_memories` |
| **4. Domain Commerce, Ops & Media** | M2 | Catalog/quotes, remote A2A Sales service (`merchant_catalog_quote`), order drafts & owner confirm, tasks/reminders, read-only finance ledger/affordability, STT/OCR/QR media extraction. | `merchants`, `products`, `quotes`, `orders`, `order_items`, `tasks`, `reminders`, `media_assets`, `extracted_fields` |
| **5. AgentPay Guardian (External Seam)** | M3 | `PaymentProposal` terms hash, `Approval` binding, AP2 mandate verification, deterministic policy engine, budget reservation, mock/SePay checkout, IPN reconciliation, immutable audit. | `budgets`, `ledger_entries`, `payment_proposals`, `approvals`, `payment_intents`, `audit_events` |

---

## 2. Ubiquitous Language & Mandatory Glossary

> [!IMPORTANT]
> **Anti-Confusion Rule (from `PLAN.md v2.0` §7):** Never use `Proposal`, `Approval`, `Authorization`, `Checkout`, `Payment State`, and `Settlement` interchangeably in code, UI copy, or docs.

| Term | Canonical Meaning | Owner / Authority | Non-Negotiable Rule |
|---|---|---|---|
| **`RequestContext`** | Server-derived caller identity (`request_id`, `tenant_id`, `user_id`, `session_id`, `role`, `locale`). | M1 Auth Middleware | Never accepted from request body or LLM output. |
| **`EvidenceRef`** | Verifiable provenance pointer (`id`, `source_type`, `source_uri`, `document_version`, `span`, `retrieved_at`, `trust_class`). | M1 RAG / M2 Tools | Every cited claim or price must point to an existing `EvidenceRef.id`. |
| **`TrustClass`** | Data provenance trust level: `TRUSTED_INTERNAL`, `UNTRUSTED_WEB`, `UNTRUSTED_A2A_PEER`, `UNTRUSTED_USER_MEDIA`. | M1 + M2 | Only `TRUSTED_INTERNAL` server records can back hard business/policy decisions; `UNTRUSTED_*` cannot grant permissions. |
| **`QuoteSnapshot`** | Versioned, time-bounded price & stock quote (`merchant_ref`, `sku`, `qty`, `unit_price_vnd`, `fee_vnd`, `total_vnd`, `quote_version`, `expires_at`). | M2 Catalog / Sales A2A | Expired quotes cannot back a valid `PaymentProposal`. |
| **`PaymentProposal`** | Immutable server-computed payment request (`proposal_id`, `version`, `items`, `subtotal_vnd`, `fee_vnd`, `total_vnd`, `currency="VND"`, `expires_at`, `canonical_terms_hash`). | M3 Guardian (M2 drafts input) | Local domain object—**NOT** an AP2 wire mandate. Totals & hash are computed by server, never LLM. |
| **`Approval`** | Explicit, authenticated user confirmation on the trusted UI binding exact `proposal_id`, `version`, `canonical_terms_hash`, `actor`, and `nonce`. | M3 Guardian + M2 UI | Transcript `"OK"`, voice alone, or stale hash is **never** a valid `Approval`. |
| **`GuardianDecision`** | Policy evaluation verdict: `DENY`, `REQUIRE_REVIEW`, or `ALLOW_TO_INITIATE_CHECKOUT` with `reason_codes[]` and `policy_version`. | M3 Guardian | `ALLOW_TO_INITIATE_CHECKOUT` means eligible to open checkout—**NOT** `PAID`. |
| **`Authorization`** | Cryptographically/policy-verified grant (`AUTHORIZED`) produced by Guardian after `Approval` + AP2/policy checks pass. | M3 Guardian | Revocable before worker claims checkout; never minted by AI runtime. |
| **`Checkout`** | Provider checkout descriptor (`CHECKOUT_PENDING`, `checkout_ref`, `redirect_url` or mock checkout screen). | M3 Guardian Provider Adapter | `provider_call_count` must remain `0` until `AUTHORIZED`. |
| **`PaymentState`** | Canonical lifecycle state: `DRAFT`, `PROPOSED`, `REVIEW_REQUIRED`, `APPROVED`, `DENIED`, `EXPIRED`, `AUTHORIZED`, `CHECKOUT_PENDING`, `PAID`, `FAILED`, `CANCELLED`, `UNKNOWN`. | M3 Guardian | `UNKNOWN` holds budget reservation until server reconciliation resolves it. |
| **`Settlement` (`PAID`)** | Authoritative terminal confirmation that funds settled via verified provider IPN/webhook or server `lookup_status` reconciliation. | M3 Guardian | Browser redirects, QR screenshots, and client clicks **never** produce `PAID`. |
| **`BudgetReservation`** | Temporarily held VND (`reserved_vnd`) between `AUTHORIZED`/`CHECKOUT_PENDING` and terminal resolution. | M3 Guardian (M2 reads) | `available_vnd = budget_vnd - spent_vnd - reserved_vnd`. |
| **`AgentResult`** | Typed output returned by any of the 5 assistants (`step_id`, `agent_id`, `status`, `summary`, `facts[]`, `evidence[]`, `proposals[]`, `warnings[]`, `errors[]`). | M1 Orchestrator Contract | Numeric `facts` come from typed tools, not freeform text. |
| **`RunMode`** | Explicit execution honesty flag: `mock`, `degraded`, `sandbox`, `local-db`. | M1 + M2 | Surfaced visibly in UI badges (`MOCK`, `DEGRADED`, `SANDBOX`). |
