# Task Breakdown `002-rag` (M1: A03, A04, A06, A08)

**Status:** Completed (Mock/Local Verified; Live Gemini Embedding/Tavily/Supabase Pending Keys) · **Owner:** M1 (AI Platform & RAG Lead)

---

| ID | Status | Deps | Est. | Deliverable, Actual Files & Verification | Test IDs |
|---|---|---|---|---|---|
| **A03** | `[x]` DONE | `A01` | 4h | `0002_m1_knowledge_rag_memory.sql` (pgvector `768`, `unaccent`, dual GIN FTS, HNSW, RLS, `match_knowledge_chunks_hybrid`), `MemoryRepository` parity, `app/rag/ingestion.py` (NFC, SHA-256 dedup, atomic `v1->v2`), `data/corpus/*.md` (7 docs), `scripts/ingest/ingest_corpus.py`. **Verify:** `ingest_corpus.py --verify-isolation` & `pytest tests/test_rag_ingestion_acl.py`. | `T04`, `T05`, `T25` |
| **A04** | `[x]` DONE | `A03` | 4h | `app/rag/{retrieval,reranker,tavily_tool,pipeline}.py` (dense + dual FTS + RRF `k=60` + rerank + PII-firewalled Tavily + `<untrusted_evidence>`), `data/eval/rag_gold_30.jsonl`. **Verify:** `run_eval.py` (`hybrid_rerank` Recall@5/MRR/nDCG@5 `1.0000`, `0` ACL/stale leaks) & `pytest tests/test_rag_hybrid_rerank_tavily.py`. | `T04`, `T07` |
| **A06** | `[x]` DONE | `A04`, `A05` | 3h | `app/memory/service.py` (`POST/GET/DELETE /api/v1/memory` with consent & TTL), `app/storage/cache.py` (`VersionedCache` Redis + memory fallback, forbids financial/auth namespaces). **Verify:** `pytest tests/test_acl_memory_cache.py`. | `T05`, `T21`, `T28` |
| **A08** | `[x]` DONE | `A04`, `A05` | 4h | `app/evaluation/{validators,judge,langsmith_eval}.py` + `scripts/eval/run_eval.py` + `docs/testing/EVAL_REPORT.md` (100% deterministic checks, max-2 bounded repair, redacted traces). **Verify:** `.\scripts\trustpay.ps1 eval` & `pytest tests/test_evaluation.py tests/test_evaluation_redaction.py`. | `T04`, `T20`, `T23` |
