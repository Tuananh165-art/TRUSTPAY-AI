# Agentic RAG, Memory & Cache Architecture (`RAG_DESIGN.md`)

**Version:** 1.0 · **Date:** 2026-11-28 · **Owner:** M1 (`A03`, `A04`, `A06`)  
**Implementation Targets:** `services/ai/app/rag/`, `services/ai/app/storage/`, `supabase/migrations/0002_m1_knowledge_rag_memory.sql`

---

## 1. Ingestion & Hybrid Retrieval Pipeline

```mermaid
flowchart TD
    Doc["Approved Source Document"] --> NFC["Unicode NFC + Sanitize"]
    NFC --> Hash["SHA-256 content_hash Dedup"]
    Hash --> Chunk["Structure-Aware Chunking (350-600 tok, 50-100 overlap)"]
    Chunk --> Embed["Gemini Embedding (gemini-embedding-001, dim=768) or Mock Vector"]
    Embed --> Store["Atomic Publish (knowledge_chunks + is_latest flip + corpus_v bump)"]

    Query["User Query (Normalized VN + RequestContext)"] --> Cache{"VersionedCache Hit?"}
    Cache -->|"Yes (ACL-keyed)"| Pack["Pack Top 4-6 EvidenceRef Chunks"]
    Cache -->|"No / Redis Down"| ACL["SQL SECURITY INVOKER / MemoryRepo ACL Filter"]
    ACL --> Dense["Dense Cosine Top 20 (pgvector)"]
    ACL --> FTS1["Sparse FTS Accent-Preserving Top 20 (simple)"]
    ACL --> FTS2["Sparse FTS Unaccented Top 20 (simple + unaccent)"]
    Dense --> RRF["RRF Fusion (k=60) + Dedup"]
    FTS1 --> RRF
    FTS2 --> RRF
    RRF --> Rerank["Rerank Top 8 (Cross-Encoder / Gemini / Lexical Fallback)"]
    Rerank --> Suf{"Sufficient Grounded Evidence?"}
    Suf -->|"Yes"| Pack
    Suf -->|"No & Public Query & budget < 2"| Tavily["Guarded Tavily Search (UNTRUSTED_WEB)"]
    Tavily --> Rerank
    Suf -->|"No & Private or Budget Exhausted"| Abstain["Abstain / Ask Clarification (T04)"]
```

---

## 2. Vietnamese Dual-FTS Rationale

Standard English FTS stemmers corrupt Vietnamese words, while PostgreSQL's `simple` configuration preserves tokens verbatim—meaning a query without tone marks (`"bao hanh ban phim co"`) fails to match `"bảo hành bàn phím cơ"` (`0` overlap). Conversely, stripping all diacritics everywhere collapses distinct Vietnamese words (`"mã"` vs `"ma"` vs `"mạ"`).

**Solution:** Index **both** columns on `knowledge_chunks`:
- `content_tsv`: `to_tsvector('simple', content)` — rewards exact tonal matches.
- `content_unaccent_tsv`: `to_tsvector('simple', unaccent(content))` — recovers unaccented mobile typing and STT variations.
Both sparse lists feed into RRF alongside dense cosine (`768`-dim) so accented exact matches rank highest while unaccented queries still achieve high recall.

---

## 3. Multi-Tenant ACL & Memory Isolation (`T05`, `T28`)

1. **Pre-Scoring Enforcement:** `match_knowledge_chunks_hybrid` (`SECURITY INVOKER`) filters rows **before** vector/FTS scoring:
   - `visibility = 'public'`, OR
   - `visibility = 'tenant' AND tenant_id = ctx.tenant_id`, OR
   - `visibility = 'private' AND tenant_id = ctx.tenant_id AND owner_id = ctx.user_id`.
   - Always requires `is_latest = true` so superseded policy documents never leak into answers (`T04`).
2. **Consented Long-Term Memory:** `user_memories` stores explicit user-approved preferences (`POST /memory`) with `consent_recorded_at`, `expires_at`, and `deleted_at`. Memory rows are `UNTRUSTED_INTERNAL` context preferences—never permission grants.
3. **Versioned Cache Isolation (`VersionedCache`):**
   - Key structure: `tp:{ns}:{tenant_id}:{scope}:{locale}:cv{corpus_v}:mv{model_v}:pv{prompt_v}:rv{retriever_v}:{query_hash}`
   - TTLs: `retrieval=300s`, `faq=900s`, `tavily=180s`.
   - **Forbidden Cache Namespaces:** `budget`, `ledger`, `payment_status`, `approval`, `guardian_decision`, `auth` throw an explicit error if passed to `VersionedCache` (`T21`).
   - Deleting a document, deleting a memory, or logging out immediately increments `corpus_v` / `scope` version and clears user-scoped entries (`T28`).
