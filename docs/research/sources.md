# Reference Sources & Grounding Inventory (`sources.md`) — TRUSTPAY AI (M1 + M2)

**Date:** 2026-11-28 · **Scope:** Authoritative specifications, corpus fixtures, and dependency references used in M1 + M2.

---

## 1. Internal Authoritative Specifications & ADRs

| Document | Path | Role |
|---|---|---|
| Engineering Constitution | [specs/constitution.md](../../specs/constitution.md) | Non-negotiable security, integer VND, identity, redaction, and M3 boundary rules |
| Workspace & 5-Agent Spec | [specs/001-workspace/spec.md](../../specs/001-workspace/spec.md) · [plan.md](../../specs/001-workspace/plan.md) | Multi-agent workspace, 5 domain assistants, BFF, Payment Review, and Audit UI |
| Agentic RAG & Memory Spec | [specs/002-rag/spec.md](../../specs/002-rag/spec.md) · [plan.md](../../specs/002-rag/plan.md) | Hybrid RAG (`pgvector` + dual Vietnamese FTS + RRF + rerank), Tavily firewall, and opt-in memory |
| Architecture & Workflows | [docs/architecture/ARCHITECTURE.md](../architecture/ARCHITECTURE.md) · [AGENT_WORKFLOW.md](../architecture/AGENT_WORKFLOW.md) · [RAG_DESIGN.md](../architecture/RAG_DESIGN.md) | C4 context/containers, trust zones, LangGraph DAG, and RAG pipeline design |
| ADRs | [0001](../adr/0001-modular-monolith-and-m1-m2-boundary.md) · [0002](../adr/0002-llm-embedding-and-rerank-strategy.md) · [0003](../adr/0003-a2a-sales-and-mock-guardian-seam.md) | Modular monolith boundary, LLM/rerank routing, and A2A + MockGuardian seam |
| Product & Audit Docs | [PRD.md](../product/PRD.md) · [DESIGN.md](../product/DESIGN.md) · [PLAN_AUDIT_M1_M2.md](../product/PLAN_AUDIT_M1_M2.md) | Vietnamese fintech UX, 10 UI states, and 7 architectural adjustments |
| Shared Contracts | [packages/contracts/openapi.yaml](../../packages/contracts/openapi.yaml) | Canonical OpenAPI 3.1 spec, Draft 2020-12 JSON Schemas, and `worked_example.json` |

---

## 2. Seeded Knowledge Corpus & Evaluation Datasets

- **Corpus Documents (`data/corpus/*.md`):** `7` synthetic Vietnamese markdown files with YAML frontmatter (`public_fintech_safety_faq.md`, `public_personal_finance_guide.md`, `merchant_a_return_policy_v1.md`, `merchant_a_return_policy_v2.md`, `tenant_a_private_receipt_note.md`, `tenant_b_confidential_policy.md`, `untrusted_injection_catalog_note.md`).
- **Evaluation Suites (`data/eval/*.jsonl`):** `single_domain_50.jsonl` (`50` prompts), `cross_domain_20.jsonl` (`20` prompts), `rag_gold_30.jsonl` (`30` queries), `voice_ocr_10.jsonl` (`10` STT/OCR/VietQR cases), `security_agent_15.jsonl` (`15` `T05`/`T07`/`T19`/`T20`/`T23` cases).

---

## 3. External Protocol & Standard References

- **A2A Protocol (`a2a-sdk==1.3.1`):** AgentCard discovery (`/.well-known/agent-card.json`) and JSON-RPC task exchange (`merchant_catalog_quote` skill).
- **EMVCo Merchant-Presented QR / NAPAS VietQR:** TLV structure (Tags `00`, `01`, `38` NAPAS AID `A000000727`, `52`, `53` currency `704` VND, `54` amount, `58` `VN`, `62` order ref, `63` CRC-16/CCITT-FALSE poly `0x1021` init `0xFFFF`).
- **PostgreSQL `pgvector` + `unaccent`:** Cosine HNSW vector similarity (`vector(768)`) fused via Reciprocal Rank Fusion (RRF) with Vietnamese `simple` and `unaccent` `tsvector` indexes.
- **OWASP Top 10 for LLM Applications & API Security:** Prompt injection data-boundary tagging (`<untrusted_evidence>`), tool allowlists without `PAYMENT_EXECUTE`, SSRF peer allowlist (`T08`), header-derived identity (`RequestContext`), and secret/PII trace redaction (`T23`).
