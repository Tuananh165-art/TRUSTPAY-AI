# ADR-0002: LLM, Embedding, Rerank & Offline Mock Strategy

- **Status:** Accepted
- **Date:** 2026-11-28
- **Owners:** M1 (`A02`, `A03`, `A04`, `A08`)
- **Context:** TRUSTPAY AI requires Vietnamese generation & tool calling, structured intent routing, evaluation judging, multilingual embeddings, and reranking, while supporting offline/CI runs without paid API keys (`US15`, `T25`, `T30`) and strictly preventing reasoning/secret leaks (`T23`).

---

## Decisions

1. **Primary Generation & Tool Calling (`DeepSeekAdapter`):**
   - Uses OpenAI-compatible SDK against `DEEPSEEK_BASE_URL=https://api.deepseek.com` with `DEEPSEEK_MODEL=deepseek-chat`.
   - **Mandatory Redaction:** Strip `reasoning_content` (both at adapter boundary and inside `redaction.py`) before storing state, returning SSE events, logging, or uploading traces (`T23`).
   - **Degraded Fallback:** If DeepSeek returns malformed JSON/tool args or times out after budget, fall back to deterministic fact-template rendering labeled `DEGRADED` (`T30`).

2. **Decision Router, Judge & Embeddings (`GeminiAdapter`):**
   - Uses official `google-genai` SDK with `GEMINI_DECISION_MODEL=gemini-2.5-flash` and `GEMINI_EVAL_MODEL=gemini-2.5-flash` using strict JSON `response_schema` and low temperature.
   - Embeddings pin `GEMINI_EMBEDDING_MODEL=gemini-embedding-001` with explicit `output_dimensionality=768` (`EMBEDDING_DIM=768`) for **both** document ingestion and retrieval queries. Never mix dimensions inside `knowledge_chunks.embedding vector(768)`.
   - Gemini verdict (`proceed|clarify|review|abstain`) is **advisory only**; deterministic rules and Guardian policy always win (`T20`).

3. **Vietnamese Hybrid Search + Rerank Strategy:**
   - Because Vietnamese users frequently type queries without diacritics (`"ban phim co duoi 1.5 trieu"`), `0002_m1_knowledge_rag_memory.sql` maintains **both** `content_tsv` (`simple`) and `content_unaccent_tsv` (`simple` + `unaccent`), fused with dense cosine (`top 20` each) via RRF (`k=60`).
   - Top `8` RRF candidates pass through a strategy-based reranker:
     - Optional local cross-encoder (`[project.optional-dependencies] rerank`) when installed and within CPU budget;
     - Bounded Gemini relevance scorer in `AI_PROVIDER_MODE=live`;
     - Deterministic Vietnamese token-overlap + RRF blend in `AI_PROVIDER_MODE=mock`.
   - Rerank scores are internal ordering signals—never displayed as calibrated confidence probabilities.

4. **Deterministic `MockLLMProvider` (`AI_PROVIDER_MODE=mock`):**
   - Default for local dev and CI: provides deterministic Vietnamese intent classification, structured tool invocation, template responses, judge validation, and normalized 768-dim deterministic hash vectors.

## Consequences

- **Positive:** CI and offline demos run deterministically with zero API cost; switching to live DeepSeek/Gemini requires only `.env` keys and `AI_PROVIDER_MODE=live`; dual FTS solves unaccented Vietnamese recall drops.
- **Negative / Trade-offs:** Deterministic hash embeddings in `mock` mode test vector pipelines and cosine math, not semantic synonymy; real semantic `Recall@5` ablations require `AI_PROVIDER_MODE=live` (tracked separately from mock CI).
- **Revisit Condition:** If `gemini-embedding-001` quotas or latency bottleneck ingestion, add an ADR to evaluate a pinned local multilingual embedding model at identical `768` dimension.
