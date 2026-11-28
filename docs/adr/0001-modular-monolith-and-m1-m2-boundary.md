# ADR-0001: Modular Monolith (`services/ai`) and Strict M1/M2 vs M3 Ownership Boundary

- **Status:** Accepted
- **Date:** 2026-11-28
- **Owners:** M1 + M2 (`S00`)
- **Context:** TRUSTPAY AI requires 5 domain assistants (Shopping, Finance, Personal, Sales, Payment), an Orchestrator, Agentic RAG, Media (STT/OCR/QR), Evaluation, a real A2A Sales peer, and an independent AgentPay Guardian (`M3`), all built in a 5-day sprint (`29/11–03/12/2026`) on a Windows host where Docker Desktop Engine is currently offline.

---

## Options Considered

1. **Option A — 8 Separate Microservices (one per assistant + RAG + Media + Guardian):** High operational overhead, duplicated auth/redaction/contracts, slow local startup without Docker, high risk of integration failure on Day 4–5.
2. **Option B — Single Monolith Merging AI + Guardian Payments:** Violates core cybersecurity requirement (`AgentPay Guardian` must remain an independent trust boundary isolated from LLM runtime and provider credentials).
3. **Option C — Modular Monolith (`services/ai`) + Separate Sales A2A Process (`:8002`) + Separate Go Guardian (`M3` `:8080`) behind `GuardianClient` Seam (Chosen):** Keeps M1/M2 core AI, RAG, 4 domain subgraphs, media, and evaluation in one clean FastAPI/LangGraph codebase with `RepositoryPort` (zero-Docker `MemoryRepository` + `PostgresRepository`), runs Sales A2A as a second process from the shared package, and isolates M3 Guardian across an explicit contract seam.

## Decision

Adopt **Option C**:
- `services/ai` houses `core`, `storage`, `llm`, `rag`, `memory`, `tools`, `clients`, `graphs`, `media`, `evaluation`, and `a2a` (domain assistants live in `tools/*_tools.py` + `graphs/subgraphs.py`).
- Database migrations are strictly partitioned by number: `0001–0049` (M1), `0050–0099` (M2), `0100+` (M3).
- M1/M2 workers never touch `services/guardian/`, `services/protocol-adapter/`, `specs/003-agentpay/`, or M3 security/AML docs.

## Consequences

- **Positive:** Sub-second pytest iteration without Docker; zero schema drift across M1/M2 modules; clear M1/M2 vs M3 blast radius; easy deployment under Compose or single-host Python + Go processes.
- **Negative / Trade-offs:** Internal module discipline is required so domain agents only access DB through `RepositoryPort` and `ToolRegistry` (enforced via unit/ACL tests).
- **Revisit Condition:** If Media ML (`faster-whisper`/`PaddleOCR`) causes memory pressure in production, extract `app/media` into a separate worker container behind the existing internal interface.
