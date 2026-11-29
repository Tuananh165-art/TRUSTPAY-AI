# Implementation Plan `002-rag` (M1 Agentic RAG, Memory & Eval)

**Status:** Active · **Date:** 2026-11-28 · **Owner:** M1

---

## 1. Component Plan

| Module | Responsibility |
|---|---|
| `services/ai/app/rag/ingestion.py` | Load markdown/JSON/PDF text, NFC normalize, SHA-256 content-hash dedup, structure-aware chunker (`256`/`512`/`768` configurable, default `450` tokens / `80` overlap), batch embedding via `EmbeddingAdapter`, atomic `doc_version` publish + `corpus_version` bump. |
| `services/ai/app/rag/retriever.py` | Dual-mode retrieval over `RepositoryPort`: calls Postgres `match_knowledge_chunks_hybrid` RPC (`SECURITY INVOKER`) or `MemoryRepository` hybrid scorer (cosine + accent/unaccent BM25-like TF/FTS + RRF `k=60`). Enforces ACL **before** scoring. |
| `services/ai/app/rag/reranker.py` | Strategy pattern: (1) local multilingual cross-encoder when `[rerank]` extra enabled, (2) Gemini structured relevance reranker when `AI_PROVIDER_MODE=live`, (3) deterministic Vietnamese token-overlap + RRF blend in `mock` mode. |
| `services/ai/app/rag/tavily_tool.py` | Guarded Tavily Search wrapper: scrubs/blocks queries containing private PII/account patterns, enforces `max_calls <= 2`, tags results `UNTRUSTED_WEB`, caches under `tavily` namespace (`180s` TTL). |
| `services/ai/app/rag/memory_service.py` | Explicit-consent `user_memories` CRUD (`POST/GET/DELETE /api/v1/memory`), TTL expiry check, and `VersionedCache.bump_version` on write/delete/logout. |
| `services/ai/app/storage/cache.py` | `VersionedCache` (`redis.asyncio` + automatic local TTL fallback), namespace key builder, explicit refusal guard for forbidden namespaces (`budget`, `ledger`, `payment`, `approval`, `auth`). |
| `services/ai/app/evaluation/` | `validators.py` (deterministic checks) + `judge.py` (Gemini structured judge + 2-loop repair) + `offline_eval.py` (ablation & held-out report generator). |

---

## 2. Database & Parity Design (`0002_m1_knowledge_rag_memory.sql`)

1. **Extensions:** `vector` (`pgvector`) and `unaccent` enabled in migration `0002`.
2. **Dual FTS Columns:** Generated/indexed `content_tsv` (`to_tsvector('simple', content)`) and `content_unaccent_tsv` (`to_tsvector('simple', unaccent(content))`) with GIN indexes, plus `embedding vector(768)` with HNSW cosine index (`vector_cosine_ops`).
3. **RLS & `SECURITY INVOKER`:** Both `knowledge_documents`, `knowledge_chunks`, and `user_memories` enable RLS. `match_knowledge_chunks_hybrid` runs as `SECURITY INVOKER` with explicit `(tenant_id, user_id)` parameters matching `RequestContext` so neither application bugs nor cache misses can leak Tenant A rows to Tenant B.
4. **Memory Parity:** `MemoryRepository` mirrors the exact ACL predicate, `is_latest` version filter, cosine similarity, accented + unaccented Vietnamese tokenization, and RRF fusion so unit/CI tests without Docker validate identical retrieval invariants.
