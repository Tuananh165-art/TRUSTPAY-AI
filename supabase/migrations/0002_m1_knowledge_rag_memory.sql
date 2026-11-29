-- ============================================================================
-- Migration: 0002_m1_knowledge_rag_memory.sql
-- Owner:     M1 (db-storage-lead / A03)
-- Scope:     pgvector, unaccent, Knowledge Documents/Chunks, User Memories,
--            and SECURITY INVOKER Hybrid Search (Dense + Dual FTS + RRF)
-- Range:     0001-0049 (M1)
-- ============================================================================

CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS unaccent;

-- ----------------------------------------------------------------------------
-- 1. knowledge_documents
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.knowledge_documents (
    id               TEXT PRIMARY KEY,
    tenant_id        TEXT NOT NULL REFERENCES public.tenants(id) ON DELETE CASCADE,
    owner_id         TEXT NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
    namespace        TEXT NOT NULL CHECK (
        namespace IN (
            'public_faq',
            'merchant_catalog',
            'personal_finance_edu',
            'private_user',
            'private_merchant'
        )
    ),
    visibility       TEXT NOT NULL CHECK (visibility IN ('public', 'tenant', 'private')),
    source_uri       TEXT NOT NULL,
    source_type      TEXT NOT NULL,
    trust_class      TEXT NOT NULL CHECK (
        trust_class IN (
            'TRUSTED_INTERNAL',
            'UNTRUSTED_WEB',
            'UNTRUSTED_A2A_PEER',
            'UNTRUSTED_USER_MEDIA'
        )
    ),
    title            TEXT NOT NULL,
    locale           TEXT NOT NULL DEFAULT 'vi-VN',
    content_hash     TEXT NOT NULL,
    version          INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1),
    is_latest        BOOLEAN NOT NULL DEFAULT TRUE,
    status           TEXT NOT NULL DEFAULT 'active' CHECK (
        status IN ('active', 'superseded', 'revoked', 'deleted')
    ),
    corpus_source    TEXT NOT NULL DEFAULT 'synthetic' CHECK (corpus_source IN ('synthetic', 'factual')),
    metadata         JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    deleted_at       TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS idx_knowledge_docs_acl
    ON public.knowledge_documents (tenant_id, visibility, is_latest, status)
    WHERE deleted_at IS NULL;

CREATE INDEX IF NOT EXISTS idx_knowledge_docs_namespace
    ON public.knowledge_documents (namespace, is_latest, updated_at DESC);

CREATE TRIGGER trg_knowledge_docs_updated_at
    BEFORE UPDATE ON public.knowledge_documents
    FOR EACH ROW EXECUTE FUNCTION public.tp_touch_updated_at();

-- ----------------------------------------------------------------------------
-- 2. knowledge_chunks
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.knowledge_chunks (
    id                    TEXT PRIMARY KEY,
    document_id           TEXT NOT NULL REFERENCES public.knowledge_documents(id) ON DELETE CASCADE,
    tenant_id             TEXT NOT NULL REFERENCES public.tenants(id) ON DELETE CASCADE,
    owner_id              TEXT NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
    visibility            TEXT NOT NULL CHECK (visibility IN ('public', 'tenant', 'private')),
    chunk_index           INTEGER NOT NULL CHECK (chunk_index >= 0),
    section               TEXT NOT NULL DEFAULT '',
    page                  INTEGER CHECK (page IS NULL OR page >= 0),
    char_start            INTEGER NOT NULL DEFAULT 0 CHECK (char_start >= 0),
    char_end              INTEGER NOT NULL DEFAULT 0 CHECK (char_end >= 0),
    content               TEXT NOT NULL,
    content_hash          TEXT NOT NULL,
    version               INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1),
    is_latest             BOOLEAN NOT NULL DEFAULT TRUE,
    embedding             vector(768) NOT NULL,
    embedding_model       TEXT NOT NULL DEFAULT 'gemini-embedding-001',
    embedding_dim         INTEGER NOT NULL DEFAULT 768 CHECK (embedding_dim = 768),
    content_tsv           tsvector GENERATED ALWAYS AS (
        to_tsvector('simple', coalesce(content, ''))
    ) STORED,
    content_unaccent_tsv  tsvector,
    metadata              JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at            TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (document_id, chunk_index, version)
);

-- Maintain content_unaccent_tsv via trigger because unaccent() is STABLE, not IMMUTABLE
CREATE OR REPLACE FUNCTION public.tp_sync_chunk_unaccent_tsv()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    NEW.content_unaccent_tsv := to_tsvector('simple', public.unaccent(coalesce(NEW.content, '')));
    RETURN NEW;
END;
$$;

CREATE TRIGGER trg_knowledge_chunks_unaccent_tsv
    BEFORE INSERT OR UPDATE OF content ON public.knowledge_chunks
    FOR EACH ROW EXECUTE FUNCTION public.tp_sync_chunk_unaccent_tsv();

CREATE INDEX IF NOT EXISTS idx_knowledge_chunks_acl
    ON public.knowledge_chunks (tenant_id, visibility, is_latest, document_id);

CREATE INDEX IF NOT EXISTS idx_knowledge_chunks_tsv_gin
    ON public.knowledge_chunks USING GIN (content_tsv);

CREATE INDEX IF NOT EXISTS idx_knowledge_chunks_unaccent_tsv_gin
    ON public.knowledge_chunks USING GIN (content_unaccent_tsv);

CREATE INDEX IF NOT EXISTS idx_knowledge_chunks_embedding_hnsw
    ON public.knowledge_chunks USING hnsw (embedding vector_cosine_ops);

-- ----------------------------------------------------------------------------
-- 3. user_memories (explicit user-consented long-term memory with retention)
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.user_memories (
    id                   TEXT PRIMARY KEY,
    tenant_id            TEXT NOT NULL REFERENCES public.tenants(id) ON DELETE CASCADE,
    user_id              TEXT NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
    scope                TEXT NOT NULL CHECK (scope IN ('preference', 'task_context', 'profile_fact')),
    memory_key           TEXT NOT NULL,
    memory_value         JSONB NOT NULL,
    provenance           TEXT NOT NULL,
    consent_recorded_at  TIMESTAMPTZ NOT NULL,
    expires_at           TIMESTAMPTZ,
    deleted_at           TIMESTAMPTZ,
    created_at           TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at           TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_user_memories_active
    ON public.user_memories (tenant_id, user_id, scope)
    WHERE deleted_at IS NULL;

CREATE TRIGGER trg_user_memories_updated_at
    BEFORE UPDATE ON public.user_memories
    FOR EACH ROW EXECUTE FUNCTION public.tp_touch_updated_at();

-- ----------------------------------------------------------------------------
-- Row-Level Security (RLS)
-- ----------------------------------------------------------------------------
ALTER TABLE public.knowledge_documents ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.knowledge_chunks ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.user_memories ENABLE ROW LEVEL SECURITY;

CREATE POLICY knowledge_docs_select_acl ON public.knowledge_documents
    FOR SELECT USING (
        deleted_at IS NULL
        AND status = 'active'
        AND (
            visibility = 'public'
            OR (
                tenant_id = public.tp_current_tenant_id()
                AND (
                    visibility = 'tenant'
                    OR (visibility = 'private' AND owner_id = public.tp_current_user_id())
                )
            )
        )
    );

CREATE POLICY knowledge_docs_write_own ON public.knowledge_documents
    FOR ALL
    USING (
        tenant_id = public.tp_current_tenant_id()
        AND owner_id = public.tp_current_user_id()
    )
    WITH CHECK (
        tenant_id = public.tp_current_tenant_id()
        AND owner_id = public.tp_current_user_id()
    );

CREATE POLICY knowledge_chunks_select_acl ON public.knowledge_chunks
    FOR SELECT USING (
        visibility = 'public'
        OR (
            tenant_id = public.tp_current_tenant_id()
            AND (
                visibility = 'tenant'
                OR (visibility = 'private' AND owner_id = public.tp_current_user_id())
            )
        )
    );

CREATE POLICY knowledge_chunks_write_own ON public.knowledge_chunks
    FOR ALL
    USING (
        tenant_id = public.tp_current_tenant_id()
        AND owner_id = public.tp_current_user_id()
    )
    WITH CHECK (
        tenant_id = public.tp_current_tenant_id()
        AND owner_id = public.tp_current_user_id()
    );

CREATE POLICY user_memories_all_own ON public.user_memories
    FOR ALL
    USING (
        tenant_id = public.tp_current_tenant_id()
        AND user_id = public.tp_current_user_id()
        AND deleted_at IS NULL
        AND (expires_at IS NULL OR expires_at > NOW())
    )
    WITH CHECK (
        tenant_id = public.tp_current_tenant_id()
        AND user_id = public.tp_current_user_id()
    );

-- ----------------------------------------------------------------------------
-- 4. SECURITY INVOKER Hybrid Search (ACL applied BEFORE scoring)
-- ----------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION public.match_knowledge_chunks_hybrid(
    query_text        TEXT,
    query_embedding   vector(768),
    p_tenant_id       TEXT,
    p_user_id         TEXT,
    p_namespaces      TEXT[] DEFAULT NULL,
    p_include_public  BOOLEAN DEFAULT TRUE,
    p_dense_top_k     INTEGER DEFAULT 20,
    p_sparse_top_k    INTEGER DEFAULT 20,
    p_rrf_k           INTEGER DEFAULT 60,
    p_limit           INTEGER DEFAULT 20
)
RETURNS TABLE (
    chunk_id          TEXT,
    document_id       TEXT,
    tenant_id         TEXT,
    owner_id          TEXT,
    namespace         TEXT,
    visibility        TEXT,
    title             TEXT,
    source_uri        TEXT,
    source_type       TEXT,
    trust_class       TEXT,
    section           TEXT,
    page              INTEGER,
    char_start        INTEGER,
    char_end          INTEGER,
    version           INTEGER,
    content           TEXT,
    updated_at        TIMESTAMPTZ,
    dense_score       DOUBLE PRECISION,
    sparse_score      DOUBLE PRECISION,
    rrf_score         DOUBLE PRECISION
)
LANGUAGE sql
STABLE
SECURITY INVOKER
AS $$
WITH acl_filtered AS (
    SELECT
        c.id AS chunk_id,
        c.document_id,
        c.tenant_id,
        c.owner_id,
        d.namespace,
        c.visibility,
        d.title,
        d.source_uri,
        d.source_type,
        d.trust_class,
        c.section,
        c.page,
        c.char_start,
        c.char_end,
        c.version,
        c.content,
        d.updated_at,
        c.embedding,
        c.content_tsv,
        c.content_unaccent_tsv
    FROM public.knowledge_chunks c
    INNER JOIN public.knowledge_documents d
        ON d.id = c.document_id
       AND d.version = c.version
    WHERE c.is_latest = TRUE
      AND d.is_latest = TRUE
      AND d.status = 'active'
      AND d.deleted_at IS NULL
      AND (p_namespaces IS NULL OR d.namespace = ANY(p_namespaces))
      AND (
          (p_include_public AND c.visibility = 'public')
          OR (
              c.tenant_id = p_tenant_id
              AND (
                  c.visibility = 'tenant'
                  OR (c.visibility = 'private' AND c.owner_id = p_user_id)
              )
          )
      )
),
dense_hits AS (
    SELECT
        af.chunk_id,
        (1.0 - (af.embedding <=> query_embedding))::DOUBLE PRECISION AS dense_score,
        ROW_NUMBER() OVER (ORDER BY af.embedding <=> query_embedding ASC) AS dense_rank
    FROM acl_filtered af
    WHERE query_embedding IS NOT NULL
    ORDER BY af.embedding <=> query_embedding ASC
    LIMIT GREATEST(p_dense_top_k, 1)
),
ts_queries AS (
    SELECT
        plainto_tsquery('simple', coalesce(query_text, '')) AS q_exact,
        plainto_tsquery('simple', public.unaccent(coalesce(query_text, ''))) AS q_unaccent
),
sparse_hits AS (
    SELECT
        af.chunk_id,
        GREATEST(
            ts_rank_cd(af.content_tsv, tq.q_exact),
            ts_rank_cd(af.content_unaccent_tsv, tq.q_unaccent)
        )::DOUBLE PRECISION AS sparse_score,
        ROW_NUMBER() OVER (
            ORDER BY GREATEST(
                ts_rank_cd(af.content_tsv, tq.q_exact),
                ts_rank_cd(af.content_unaccent_tsv, tq.q_unaccent)
            ) DESC
        ) AS sparse_rank
    FROM acl_filtered af
    CROSS JOIN ts_queries tq
    WHERE length(trim(coalesce(query_text, ''))) > 0
      AND (
          af.content_tsv @@ tq.q_exact
          OR af.content_unaccent_tsv @@ tq.q_unaccent
      )
    ORDER BY sparse_score DESC
    LIMIT GREATEST(p_sparse_top_k, 1)
),
combined AS (
    SELECT
        COALESCE(d.chunk_id, s.chunk_id) AS chunk_id,
        COALESCE(d.dense_score, 0.0) AS dense_score,
        COALESCE(s.sparse_score, 0.0) AS sparse_score,
        (
            CASE WHEN d.dense_rank IS NOT NULL THEN 1.0 / (p_rrf_k + d.dense_rank) ELSE 0.0 END
            + CASE WHEN s.sparse_rank IS NOT NULL THEN 1.0 / (p_rrf_k + s.sparse_rank) ELSE 0.0 END
        )::DOUBLE PRECISION AS rrf_score
    FROM dense_hits d
    FULL OUTER JOIN sparse_hits s ON s.chunk_id = d.chunk_id
)
SELECT
    af.chunk_id,
    af.document_id,
    af.tenant_id,
    af.owner_id,
    af.namespace,
    af.visibility,
    af.title,
    af.source_uri,
    af.source_type,
    af.trust_class,
    af.section,
    af.page,
    af.char_start,
    af.char_end,
    af.version,
    af.content,
    af.updated_at,
    cb.dense_score,
    cb.sparse_score,
    cb.rrf_score
FROM combined cb
INNER JOIN acl_filtered af ON af.chunk_id = cb.chunk_id
ORDER BY cb.rrf_score DESC, cb.dense_score DESC, cb.sparse_score DESC
LIMIT GREATEST(p_limit, 1);
$$;
