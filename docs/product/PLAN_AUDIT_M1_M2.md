# TRUSTPAY AI — Practitioner Audit of `PLAN.md` (v1.0 vs v2.0) & Master Prompt (M1 + M2)

**Date:** 2026-11-28 · **Author:** `specs-docs-lead` (S00) · **Scope:** M1 (AI Platform & RAG) + M2 (Domain Assistants, Sales A2A, Media, Web UI)  
**Target Reviewed:** `PLAN.md` (v1.0 on branch `multiagent` vs v2.0 on `origin/main` commit `b961574`) and `TRUSTPAY_AI_MASTER_PROMPT_CODEX.md`.

---

## 1. Executive Summary & Git Drift Warning

### Critical Repository Drift Detected
During S00 discovery (`git branch -a`, `git show origin/main:PLAN.md`), we observed a material divergence between branches:
- **Local branch `multiagent` (`HEAD 6e8a748`):** Contains `PLAN.md` **v1.0** (151 lines) — compact high-level summary, fewer worked numeric examples, looser task ordering.
- **Remote `origin/main` (`b961574`):** Contains `PLAN.md` **v2.0** (331 lines) — substantially stronger specification containing the exact **worked example numbers** (`budget_vnd=3,000,000`, `spent_vnd=600,000`, `reserved_vnd=100,000`, `available_vnd=2,300,000`, `per_tx_cap_vnd=1,500,000`, Quote A `1,200,000+30,000`, Quote B `1,450,000+60,000`, Quote C `890,000+25,000`), explicit `PaymentProposal` / `GuardianDecision` / `AgentResult` fields, API conventions (`POST /orders/{id}/confirm`, `POST /memory`), and the `0001/0050/0100` domain migration split.

> [!WARNING]
> **Actionable Drift Mitigation:** Because M1/M2 workers are forbidden from editing `PLAN.md` on disk, all specs, schemas, seed data, and fixtures in `specs/`, `packages/contracts/`, and `docs/` **MUST anchor on `PLAN.md v2.0` (`origin/main`)** as the canonical business baseline while preserving compatibility with `TRUSTPAY_AI_MASTER_PROMPT_CODEX.md`.

### Verified Host Environment vs `PLAN.md` Baseline Snapshot
`PLAN.md` v1.0/v2.0 documented an earlier machine baseline (`Node 24.22.1`, `Python 3.11.9`, `Go 1.26.10`, `ffmpeg 8.1.1`). On the **actual current Windows build host** (`d:\1.Cong_Viec\thi\TRUSTPAY-AI`), verification on 2026-11-28 observed:
- **Node:** `v22.14.0`, **Corepack:** `0.31.0`, **pnpm:** `10.11.0`
- **Python:** `3.13.11` on system PATH; `uv 0.9.17` with `cpython-3.12.12` at `D:\antigravity\.local\uv-python\cpython-3.12.12-windows-x86_64-none\python.exe` (and `Python 3.11.4` locally installed)
- **Docker:** CLI `29.0.1` (`docker-compose v2.40.3-desktop.1`) installed, **Docker Engine daemon NOT running** (`npipe:////./pipe/dockerDesktopLinuxEngine` unavailable)
- **Go & ffmpeg:** `go` and `ffmpeg` are **NOT on PATH** in this shell environment

**Implication:** Any plan assuming Docker Desktop, Supabase CLI, Go toolchain, or `ffmpeg` binary on Day 1 without a zero-Docker/pure-Python fallback would stall M1/M2 completely.

---

## 2. What Is Already Solid in `PLAN.md v2.0` & Master Prompt

1. **Clear Separation of Concerns (AI Proposals vs Guardian Authority):** Treating LLMs and A2A peers strictly as untrusted proposal/fact producers while keeping policy, budget reservation, AP2 verification, and checkout initiation inside `AgentPay Guardian` (`M3`) solves the core agentic fintech risk (prompt injection cannot trigger payments).
2. **Exact Numeric Worked Example:** Pinning concrete integer VND values in `PLAN.md v2.0` eliminates ambiguity between `spent_vnd`, `reserved_vnd`, `available_vnd`, and fee-inclusive `per_tx_cap_vnd` validation (`1,450,000 + 60,000 = 1,510,000 > 1,500,000` must fail cap check).
3. **27-Ticket DAG & Tracer-Bullet Sequencing:** Focusing Day 1–2 on a vertical tracer bullet (`shopping → finance → proposal → mock Guardian → receipt`) before expanding all 5 agents, full RAG, and SePay sandbox prevents late integration failure.
4. **30-Case Mandatory Security & Correctness Matrix (`T01–T30`):** Including negative assertions (`provider_call_count == 0`), concurrency (`T12`, `T29`), stale approval (`T14`), and trace redaction (`T23`) prevents "happy-path-only" demo theater.
5. **Dual-Mode Realism (`MOCK` / `DEGRADED` / `SANDBOX`):** Requiring honest UI/API badges and separating mock CI gates from opt-in live API / SePay sandbox gates keeps the 5-day sprint deliverable even if external credentials or callbacks are `BLOCKED`.

---

## 3. Seven Battle-Tested Practitioner Adjustments for M1 + M2

To turn `PLAN.md v2.0` into a reliable, fast-iterating system within a 5-day hackathon sprint (`29/11–03/12/2026`), M1 and M2 adopt these 7 architectural adjustments:

### Adjustment 1 — Modular Monolith Inside `services/ai` (4 Subgraphs + Shared Core)
- **Critique of Naive Reading:** Splitting Shopping, Finance, Personal, Payment, Orchestrator, RAG, Media, and Evaluation into separate FastAPI microservices would burn >40% of sprint time on Docker networking, duplicated auth middleware, and serialization bugs.
- **Practitioner Decision:** Run **one** `services/ai` modular monolith (FastAPI + LangGraph) containing clean internal module boundaries (`core`, `storage`, `llm`, `rag`, `agents/{shopping,finance,personal,payment,sales}`, `graphs`, `media`, `evaluation`, `a2a`), enforcing strict auth/ACL at the shared `RepositoryPort` and `ToolRegistry`.

### Adjustment 2 — Two-Process A2A Sales Server from the Shared `services/ai` Codebase
- **Critique:** `PLAN.md` mandates a real two-process A2A exchange (`Orchestrator → Sales Agent`) using the official `a2a-sdk`, yet duplicating repository/catalog/auth code into a second repo would cause immediate schema drift.
- **Practitioner Decision:** Keep Sales Agent (`app.a2a.sales_server`) inside `services/ai` sharing `app.core` and `app.storage`, and launch it as a **separate OS process / container** on port `8002` (`A2A_SALES_URL=http://127.0.0.1:8002`) with its own Agent Card, `merchant_catalog_quote` skill, and HMAC/Bearer peer auth (`A2A_SHARED_SECRET`). If the Sales process is down or times out, the Orchestrator degrades gracefully (`T08`) rather than crashing.

### Adjustment 3 — Zero-Docker `MemoryRepository` with Strict Contract & SQL Parity
- **Critique:** `PLAN.md` relies heavily on local Supabase (`Postgres + pgvector + RLS`) and Redis. Because Docker Engine is offline on the Windows host (and CI runners shouldn't wait for heavy Supabase containers for unit/contract suites), hard-coupling `services/ai` to a live Postgres socket would block every test.
- **Practitioner Decision:** Introduce `RepositoryPort` (`services/ai/app/storage/base.py`) with two symmetrical implementations:
  1. `MemoryRepository` (`STORAGE_BACKEND=memory`, default for fast dev/CI): enforces exact Tenant A/B ACL, `worked_example.json` seed values, atomic idempotency keys, optimistic `expected_version`, and 24h media expiry (`T05`, `T15`, `T28`).
  2. `PostgresRepository` (`STORAGE_BACKEND=postgres`): uses `psycopg` async pool against Supabase migrations `0001–0099` with `SECURITY INVOKER` hybrid search and RLS.
  Likewise, `VersionedCache` wraps `redis.asyncio` with automatic fallback to an in-process TTL cache when Redis is unreachable (`T21`), explicitly refusing to cache budget, approval, or payment states.

### Adjustment 4 — Dual Accent-Preserving + Unaccent Vietnamese FTS Alongside pgvector
- **Critique:** `PLAN.md` suggests Postgres `simple` FTS configuration for Vietnamese. In real Vietnamese user queries, users frequently omit diacritics on mobile/chat (`"ban phim co duoi 1.5 trieu"`, `"chinh sach doi tra"`) while merchant catalogs and policies use proper Unicode NFC diacritics (`"bàn phím cơ"`, `"chính sách đổi trả"`). Using `simple` alone produces `0` FTS recall on unaccented queries!
- **Practitioner Decision:** Maintain **two** FTS `tsvector` columns in `0002_m1_knowledge_rag_memory.sql` (and mirrored tokenization in `MemoryRepository`):
  1. `content_tsv` (`to_tsvector('simple', content)`) — high precision when diacritics match (distinguishes `"ma"` vs `"mã"` vs `"má"`).
  2. `content_unaccent_tsv` (`to_tsvector('simple', unaccent(content))`) — high recall when users type without diacritics.
  Merge dense cosine (`gemini-embedding-001`, pinned at `768` dims) + both sparse signals via weighted RRF (`k=60`), then rerank top 8 via local/Gemini/lexical-overlap fallback reranker, packing 4–6 chunks.

### Adjustment 5 — Deterministic Vietnamese Money & Constraint Parser (Never Trust LLM Numbers)
- **Critique:** Vietnamese users express amounts in highly varied shorthand: `"1,5 triệu"`, `"1.5tr"`, `"1tr5"`, `"1500k"`, `"1.200.000đ"`, `"dưới 1,5 triệu"`, `"tầm 900 nghìn"`. Relying solely on LLM slot extraction occasionally turns `"1tr5"` into `150000` or `1.5` float.
- **Practitioner Decision:** Build a pure, deterministic Vietnamese currency parser (`services/ai/app/core/money.py`) tested with property-based `hypothesis` tests. The parser runs during input normalization before routing and cross-checks any LLM-extracted budget slot. All calculations (`total = unit_price * qty + fee`, `available = budget - spent - reserved`) execute strictly in Python integer arithmetic.

### Adjustment 6 — Monotonic-Cursor `RunManager` for SSE Reconnect & Interrupt Safety
- **Critique:** Browser SSE connections drop on mobile networks or page reloads, and `Next.js` route transitions can open duplicate event listeners. Without monotonic event IDs and replayable buffering, clients miss `proposal.ready` or duplicate `payment.pending` UI cards.
- **Practitioner Decision:** Implement an authoritative `RunManager` emitting sequenced `SSEEvent` frames (`seq`, `event_id`, `run_id`, `type`, `timestamp`, `payload`) with `Last-Event-ID` / `?cursor=` replay support and client-side `event_id` deduplication, paired with `GET /api/v1/chat/runs/{id}` as the canonical resync endpoint. Furthermore, LangGraph `interrupt()` pauses before any `CONFIRMED_WRITE` or `PAYMENT_EXECUTE` step, and side effects execute in dedicated confirmed-action endpoints—never inside replayable graph nodes.

### Adjustment 7 — `GuardianClient` Port Seam for Independent M1/M2 vs M3 Delivery
- **Critique:** `PLAN.md` marks `C01–C04` (`M3`) as hard predecessors for `A09` and `B07`. Waiting for M3's Go binary and AP2 verifier before testing the full UI/Orchestrator flow creates critical-path starvation.
- **Practitioner Decision:** Define an explicit `GuardianClient` port in M1/M2 (`services/ai/app/a2a/guardian_client.py` + typed BFF client in `apps/web`) backed by:
  - `MockGuardianClient`: deterministic state machine (`DRAFT → PROPOSED → REVIEW_REQUIRED → APPROVED → AUTHORIZED → CHECKOUT_PENDING → PAID | DENIED | UNKNOWN`) implementing exact `worked_example.json` rules, `canonical_terms_hash` validation, reservation math, and `provider_call_count` tracking (`0` when denied/unapproved).
  - `HttpGuardianClient`: real HTTP/A2A adapter pointing at `GUARDIAN_INTERNAL_URL=http://127.0.0.1:8080` once M3 is ready.
  Both modes validate against the exact same JSON Schemas in `packages/contracts/schemas/`.

---

## 4. Updated Risk Register (M1 + M2)

| Risk | Likelihood | Impact | Mitigation Built into Specs |
|---|---|---|---|
| Docker Engine offline on dev/judge laptop | **High** (observed) | High | `STORAGE_BACKEND=memory` + in-memory cache fallback + `MockLLMProvider` + `MockGuardianClient` |
| `ffmpeg` / `paddleocr` / `faster-whisper` missing on Windows dev machine | **High** (observed) | Medium | Isolate ML deps in `pyproject.toml` `[project.optional-dependencies] media-ml`; clean degraded/fixture fallback with honest error envelope |
| `DeepSeek` reasoning leakage or malformed tool JSON | Medium | High | `redaction.py` strips `reasoning_content`; strict Pydantic validation + max 2 bounded repairs + deterministic template fallback (`DEGRADED`) |
| `PLAN.md` v1.0 vs v2.0 branch mismatch | **Observed** | Medium | Pin `PLAN.md v2.0` (`origin/main`) values in `packages/contracts/fixtures/worked_example.json` and document drift here |
| Prompt injection in merchant catalog / Tavily / QR | High | Critical | `trust_class` tagging, strict tool allowlists, non-LLM `GuardianClient` / `Guardian` checks, negative tests (`T07`, `T20`) |
