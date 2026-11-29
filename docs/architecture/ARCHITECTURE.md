# System Architecture (`ARCHITECTURE.md`) — TRUSTPAY AI (M1 + M2)

**Version:** 1.0 · **Date:** 2026-11-28 · **Scope:** M1 + M2 Runtime, Trust Boundaries & C4 Views  
**Companion Seam:** M3 (`AgentPay Guardian` — `services/guardian/`, `specs/003-agentpay/`)

---

## 1. C4 Level 1 — System Context

```mermaid
flowchart LR
    Buyer["Individual Buyer or Reviewer (Browser)"] --> Web["Next.js Web Workspace (:3000)"]
    Merchant["Micro-Merchant Owner (Browser)"] --> Web
    Web --> Auth["Supabase Auth / Demo Token Issuer"]
    Web --> AI["TRUSTPAY AI Modular Monolith (:8001)"]
    Web --> Guardian["M3 AgentPay Guardian (:8080)"]
    AI <-->|"A2A Protocol + Auth Token"| Sales["Sales A2A Server (:8002)"]
    AI -->|"GuardianClient Seam"| Guardian
    AI --> CloudAI["DeepSeek, Gemini, Tavily, LangSmith (Opt-In)"]
    Guardian --> PaymentRail["Mock Provider or SePay Sandbox (M3)"]
```

---

## 2. C4 Level 2 — Container & Process Architecture

| Process / Container | Port | Owner | Responsibility & Trust Level |
|---|---|---|---|
| **Web Workspace (`apps/web`)** | `:3000` | M2 | Next.js App Router BFF + UI (`Workspace`, `Payment Review`, `Guardian Audit`, `Settings`). Holds user session; **never** holds LLM keys, Supabase service role, or provider secrets. |
| **AI Core (`services/ai`, `app.main`)** | `:8001` | M1 + M2 | FastAPI + LangGraph Orchestrator, 4 internal domain subgraphs (`shopping`, `finance`, `personal`, `payment`), Agentic RAG, Media STT/OCR/QR, Deterministic + Gemini Eval, `RunManager` SSE. Untrusted proposal producer backed by server ACL `RepositoryPort`. |
| **Sales A2A Peer (`services/ai`, `app.a2a.sales_server`)** | `:8002` | M2 | Separate OS process running `a2a-sdk` HTTP server (`merchant_catalog_quote` skill). Shares `app.core` & `app.storage`; enforces `tenant_id` ACL and `A2A_SHARED_SECRET`. |
| **Guardian (`services/guardian`)** | `:8080` | M3 | Independent Go service owning policy, AP2 proof verification, budget reservation, mock/SePay checkout, IPN webhook, and append-only audit. Represented in M1/M2 via `GuardianClient` port (`MockGuardianClient` default). |
| **Data & Cache (`Postgres/pgvector` + `Redis`)** | `:5432` / `:6379` | M1/M2/M3 | Authoritative persistence (`0001–0049` M1, `0050–0099` M2, `0100+` M3) + versioned retrieval cache. Zero-Docker local mode uses `MemoryRepository` + in-memory cache fallback with identical ACL semantics. |

---

## 3. Trust Boundaries & Security Controls

```mermaid
flowchart TD
    subgraph UntrustedZone["Zone A: Untrusted Inputs and Peers"]
        UIn["Voice Audio / Invoice Image / QR / Chat Text"]
        Tav["Tavily Web Snippets (UNTRUSTED_WEB)"]
        Peer["Sales A2A Artifact (UNTRUSTED_A2A_PEER)"]
        LLM["DeepSeek / Gemini Outputs"]
    end

    subgraph TrustedAppZone["Zone B: M1/M2 Server Enforcement (:8001)"]
        AuthCtx["Auth Middleware -> RequestContext (Header Derived)"]
        Val["Pydantic + VN Money Parser + DAG Policy"]
        Repo["RepositoryPort (Tenant A/B ACL + Idempotency)"]
        Eval["Deterministic Validator + Redactor (T23)"]
    end

    subgraph GuardianZone["Zone C: M3 Authoritative Payment Boundary (:8080)"]
        GPort["GuardianClient Port (Mock or HTTP)"]
        Policy["Deterministic Go Policy + Canonical Hash + Ledger Hold"]
        Rail["Mock Provider / SePay Sandbox (0 calls if DENY)"]
    end

    UIn --> AuthCtx
    AuthCtx --> Val
    Tav --> Eval
    Peer --> Val
    LLM --> Eval
    Val --> Repo
    Eval --> GPort
    GPort --> Policy
    Policy --> Rail
```

**Core Boundary Rules:**
1. **Zone A -> Zone B:** All external text, STT transcripts, OCR/QR fields, Tavily results, and A2A peer quotes are tagged with `TrustClass` and validated by Pydantic schemas + deterministic code before entering state or generating proposals.
2. **Zone B -> Zone C:** M1/M2 cannot mutate `budgets`, `ledger_entries` (authoritative debits), `approvals`, or `payment_intents`. Only `GuardianClient` submits proposals and reads canonical `GuardianDecision` / `PaymentStatus`.
3. **Zero Secret Egress:** `redaction.py` strips API keys, JWTs, `reasoning_content`, and PII prior to logs or LangSmith spans; browser BFF receives only public/masked fields (`receipt_ref`, masked merchant ID).

---

## 4. End-to-End North-Star Sequence Diagram

```mermaid
sequenceDiagram
    actor User as "User (Browser)"
    participant Web as "Next.js UI (:3000)"
    participant AI as "AI Orchestrator (:8001)"
    participant Sales as "Sales A2A (:8002)"
    participant Guard as "Guardian / MockGuardian (:8080)"

    User->>Web: "Record VN voice or enter text"
    Web->>AI: "POST /api/v1/media/audio (optional)"
    AI-->>Web: "Editable transcript (UNTRUSTED_USER_MEDIA)"
    User->>Web: "Confirm transcript and send chat run"
    Web->>AI: "POST /api/v1/chat/runs"
    Web->>AI: "GET /api/v1/chat/runs/{id}/events (SSE cursor)"
    AI->>Sales: "A2A merchant_catalog_quote (auth token)"
    Sales-->>AI: "QuoteSnapshot list (<=3 items, expiry, EvidenceRef)"
    AI->>AI: "Finance code calc + Eval deterministic check"
    AI->>Guard: "POST /api/v1/guardian/proposals (server terms)"
    Guard-->>AI: "PaymentProposal (canonical_terms_hash, version)"
    AI-->>Web: "SSE proposal.ready + approval.required"
    User->>Web: "Review exact terms & click Xac nhan dieu khoan"
    Web->>Guard: "POST /proposals/{id}/approve (expected_version, hash, Idempotency-Key)"
    Guard-->>Web: "GuardianDecision (ALLOW_TO_INITIATE_CHECKOUT)"
    User->>Web: "Click Mo checkout"
    Web->>Guard: "POST /payments/{id}/checkout"
    Guard-->>Web: "PaymentStatus CHECKOUT_PENDING"
    Guard-->>Web: "Verified mock/IPN reconciliation -> PAID (after commit)"
```
