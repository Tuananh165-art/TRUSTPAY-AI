-- ============================================================================
-- TRUSTPAY AI (M1 + M2) — COMPLETE DATABASE SCHEMA & DETERMINISTIC SEED
-- Generated for Supabase SQL Editor / psql deployment
-- GENERATED/UNVERIFIED aggregate. Canonical inputs are migrations and seed.sql;
-- compare before use and do not treat this file as an independent source.
-- ============================================================================


-- >>> START FILE: 0001_m1_auth_tenants_chat.sql <<<

-- ============================================================================
-- Migration: 0001_m1_auth_tenants_chat.sql
-- Owner:     M1 (db-storage-lead / A03)
-- Scope:     Tenants, Profiles, Memberships, Chat Threads, Checkpoints, Runs
-- Range:     0001-0049 (M1)
-- ============================================================================

CREATE EXTENSION IF NOT EXISTS pgcrypto;

-- ----------------------------------------------------------------------------
-- Session Context Helpers (compatible with both Supabase JWT claims & SET LOCAL)
-- ----------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION public.tp_current_tenant_id()
RETURNS TEXT
LANGUAGE sql
STABLE
AS $$
    SELECT COALESCE(
        NULLIF(current_setting('app.current_tenant_id', true), ''),
        NULLIF(current_setting('request.jwt.claims', true), '')::jsonb ->> 'tenant_id'
    );
$$;

CREATE OR REPLACE FUNCTION public.tp_current_user_id()
RETURNS TEXT
LANGUAGE sql
STABLE
AS $$
    SELECT COALESCE(
        NULLIF(current_setting('app.current_user_id', true), ''),
        NULLIF(current_setting('request.jwt.claims', true), '')::jsonb ->> 'user_id',
        NULLIF(current_setting('request.jwt.claims', true), '')::jsonb ->> 'sub'
    );
$$;

CREATE OR REPLACE FUNCTION public.tp_touch_updated_at()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    NEW.updated_at := NOW();
    RETURN NEW;
END;
$$;

-- ----------------------------------------------------------------------------
-- 1. tenants
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.tenants (
    id          TEXT PRIMARY KEY,
    slug        TEXT NOT NULL UNIQUE,
    name        TEXT NOT NULL,
    locale      TEXT NOT NULL DEFAULT 'vi-VN',
    status      TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'suspended')),
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TRIGGER trg_tenants_updated_at
    BEFORE UPDATE ON public.tenants
    FOR EACH ROW EXECUTE FUNCTION public.tp_touch_updated_at();

-- ----------------------------------------------------------------------------
-- 2. profiles
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.profiles (
    id            TEXT PRIMARY KEY,
    auth_user_id  UUID UNIQUE,
    email         TEXT UNIQUE,
    display_name  TEXT NOT NULL,
    locale        TEXT NOT NULL DEFAULT 'vi-VN',
    timezone      TEXT NOT NULL DEFAULT 'Asia/Ho_Chi_Minh',
    created_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TRIGGER trg_profiles_updated_at
    BEFORE UPDATE ON public.profiles
    FOR EACH ROW EXECUTE FUNCTION public.tp_touch_updated_at();

-- ----------------------------------------------------------------------------
-- 3. memberships
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.memberships (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id   TEXT NOT NULL REFERENCES public.tenants(id) ON DELETE CASCADE,
    user_id     TEXT NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
    role        TEXT NOT NULL CHECK (role IN ('personal', 'merchant', 'reviewer', 'admin')),
    status      TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'revoked')),
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (tenant_id, user_id)
);

CREATE INDEX IF NOT EXISTS idx_memberships_tenant_user
    ON public.memberships (tenant_id, user_id)
    WHERE status = 'active';

-- ----------------------------------------------------------------------------
-- 4. conversations
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.conversations (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id   TEXT NOT NULL REFERENCES public.tenants(id) ON DELETE CASCADE,
    user_id     TEXT NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
    thread_id   TEXT NOT NULL,
    title       TEXT NOT NULL DEFAULT '',
    locale      TEXT NOT NULL DEFAULT 'vi-VN',
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (tenant_id, user_id, thread_id)
);

CREATE INDEX IF NOT EXISTS idx_conversations_tenant_user_updated
    ON public.conversations (tenant_id, user_id, updated_at DESC);

CREATE TRIGGER trg_conversations_updated_at
    BEFORE UPDATE ON public.conversations
    FOR EACH ROW EXECUTE FUNCTION public.tp_touch_updated_at();

-- ----------------------------------------------------------------------------
-- 5. messages
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.messages (
    id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    conversation_id  UUID NOT NULL REFERENCES public.conversations(id) ON DELETE CASCADE,
    tenant_id        TEXT NOT NULL REFERENCES public.tenants(id) ON DELETE CASCADE,
    user_id          TEXT NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
    role             TEXT NOT NULL CHECK (role IN ('user', 'assistant', 'system', 'tool')),
    content          TEXT NOT NULL,
    metadata         JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_messages_conv_created
    ON public.messages (conversation_id, created_at ASC);

CREATE INDEX IF NOT EXISTS idx_messages_tenant_user_created
    ON public.messages (tenant_id, user_id, created_at DESC);

-- ----------------------------------------------------------------------------
-- 6. checkpoints (LangGraph per-user/thread state)
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.checkpoints (
    id                    UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id             TEXT NOT NULL REFERENCES public.tenants(id) ON DELETE CASCADE,
    user_id               TEXT NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
    thread_id             TEXT NOT NULL,
    checkpoint_ns         TEXT NOT NULL DEFAULT 'default',
    checkpoint_id         TEXT NOT NULL,
    parent_checkpoint_id  TEXT,
    state_payload         JSONB NOT NULL DEFAULT '{}'::jsonb,
    metadata              JSONB NOT NULL DEFAULT '{}'::jsonb,
    version               BIGINT NOT NULL DEFAULT 1 CHECK (version >= 1),
    created_at            TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (tenant_id, user_id, thread_id, checkpoint_ns, checkpoint_id)
);

CREATE INDEX IF NOT EXISTS idx_checkpoints_lookup
    ON public.checkpoints (tenant_id, user_id, thread_id, created_at DESC);

-- ----------------------------------------------------------------------------
-- 7. agent_runs
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.agent_runs (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    request_id      TEXT NOT NULL UNIQUE,
    tenant_id       TEXT NOT NULL REFERENCES public.tenants(id) ON DELETE CASCADE,
    user_id         TEXT NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
    session_id      TEXT NOT NULL,
    thread_id       TEXT NOT NULL,
    status          TEXT NOT NULL CHECK (
        status IN (
            'queued',
            'running',
            'clarification_required',
            'completed',
            'failed',
            'cancelled',
            'degraded'
        )
    ),
    intents         JSONB NOT NULL DEFAULT '[]'::jsonb,
    last_event_seq  BIGINT NOT NULL DEFAULT 0 CHECK (last_event_seq >= 0),
    error_code      TEXT,
    error_message   TEXT,
    started_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    completed_at    TIMESTAMPTZ,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_agent_runs_tenant_user_created
    ON public.agent_runs (tenant_id, user_id, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_agent_runs_status
    ON public.agent_runs (tenant_id, status, created_at DESC);

-- ----------------------------------------------------------------------------
-- 8. agent_steps
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.agent_steps (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    run_id          UUID NOT NULL REFERENCES public.agent_runs(id) ON DELETE CASCADE,
    tenant_id       TEXT NOT NULL REFERENCES public.tenants(id) ON DELETE CASCADE,
    user_id         TEXT NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
    step_id         TEXT NOT NULL,
    agent_id        TEXT NOT NULL,
    status          TEXT NOT NULL CHECK (
        status IN ('pending', 'running', 'completed', 'failed', 'skipped', 'degraded')
    ),
    task_id         TEXT,
    context_id      TEXT,
    latency_ms      INTEGER CHECK (latency_ms IS NULL OR latency_ms >= 0),
    token_usage     JSONB NOT NULL DEFAULT '{}'::jsonb,
    safe_trace_ref  TEXT,
    result_summary  JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (run_id, step_id)
);

CREATE INDEX IF NOT EXISTS idx_agent_steps_run
    ON public.agent_steps (run_id, created_at ASC);

CREATE INDEX IF NOT EXISTS idx_agent_steps_tenant_user
    ON public.agent_steps (tenant_id, user_id, created_at DESC);

CREATE TRIGGER trg_agent_steps_updated_at
    BEFORE UPDATE ON public.agent_steps
    FOR EACH ROW EXECUTE FUNCTION public.tp_touch_updated_at();

-- ----------------------------------------------------------------------------
-- Row-Level Security (RLS)
-- ----------------------------------------------------------------------------
ALTER TABLE public.tenants ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.profiles ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.memberships ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.conversations ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.messages ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.checkpoints ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.agent_runs ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.agent_steps ENABLE ROW LEVEL SECURITY;

-- tenants: visible only to current tenant
CREATE POLICY tenants_select_own ON public.tenants
    FOR SELECT USING (id = public.tp_current_tenant_id());

-- profiles: visible to own user or members of same tenant
CREATE POLICY profiles_select_scoped ON public.profiles
    FOR SELECT USING (
        id = public.tp_current_user_id()
        OR EXISTS (
            SELECT 1
            FROM public.memberships m
            WHERE m.user_id = profiles.id
              AND m.tenant_id = public.tp_current_tenant_id()
              AND m.status = 'active'
        )
    );

CREATE POLICY profiles_update_own ON public.profiles
    FOR UPDATE USING (id = public.tp_current_user_id())
    WITH CHECK (id = public.tp_current_user_id());

-- memberships: tenant-scoped read
CREATE POLICY memberships_select_tenant ON public.memberships
    FOR SELECT USING (tenant_id = public.tp_current_tenant_id());

-- conversations: tenant + user isolation
CREATE POLICY conversations_all_own ON public.conversations
    FOR ALL
    USING (
        tenant_id = public.tp_current_tenant_id()
        AND user_id = public.tp_current_user_id()
    )
    WITH CHECK (
        tenant_id = public.tp_current_tenant_id()
        AND user_id = public.tp_current_user_id()
    );

-- messages: tenant + user isolation
CREATE POLICY messages_all_own ON public.messages
    FOR ALL
    USING (
        tenant_id = public.tp_current_tenant_id()
        AND user_id = public.tp_current_user_id()
    )
    WITH CHECK (
        tenant_id = public.tp_current_tenant_id()
        AND user_id = public.tp_current_user_id()
    );

-- checkpoints: tenant + user isolation
CREATE POLICY checkpoints_all_own ON public.checkpoints
    FOR ALL
    USING (
        tenant_id = public.tp_current_tenant_id()
        AND user_id = public.tp_current_user_id()
    )
    WITH CHECK (
        tenant_id = public.tp_current_tenant_id()
        AND user_id = public.tp_current_user_id()
    );

-- agent_runs: tenant + user isolation
CREATE POLICY agent_runs_all_own ON public.agent_runs
    FOR ALL
    USING (
        tenant_id = public.tp_current_tenant_id()
        AND user_id = public.tp_current_user_id()
    )
    WITH CHECK (
        tenant_id = public.tp_current_tenant_id()
        AND user_id = public.tp_current_user_id()
    );

-- agent_steps: tenant + user isolation
CREATE POLICY agent_steps_all_own ON public.agent_steps
    FOR ALL
    USING (
        tenant_id = public.tp_current_tenant_id()
        AND user_id = public.tp_current_user_id()
    )
    WITH CHECK (
        tenant_id = public.tp_current_tenant_id()
        AND user_id = public.tp_current_user_id()
    );


-- >>> END FILE: 0001_m1_auth_tenants_chat.sql <<<


-- >>> START FILE: 0002_m1_knowledge_rag_memory.sql <<<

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


-- >>> END FILE: 0002_m1_knowledge_rag_memory.sql <<<


-- >>> START FILE: 0050_m2_catalog_orders_tasks_media.sql <<<

-- ============================================================================
-- Migration: 0050_m2_catalog_orders_tasks_media.sql
-- Owner:     M2 / Storage Lead (db-storage-lead / A03)
-- Scope:     Merchants, Products, Quotes, Orders, Order Items, Tasks,
--            Reminders, Media Assets, Extracted Fields, Idempotency Records
-- Range:     0050-0099 (M2)
-- ============================================================================

-- ----------------------------------------------------------------------------
-- 1. merchants
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.merchants (
    id                  TEXT PRIMARY KEY,
    tenant_id           TEXT NOT NULL REFERENCES public.tenants(id) ON DELETE CASCADE,
    owner_user_id       TEXT NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
    display_name        TEXT NOT NULL,
    masked_account_ref  TEXT NOT NULL,
    status              TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'suspended')),
    verified            BOOLEAN NOT NULL DEFAULT TRUE,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_merchants_tenant
    ON public.merchants (tenant_id, status);

CREATE TRIGGER trg_merchants_updated_at
    BEFORE UPDATE ON public.merchants
    FOR EACH ROW EXECUTE FUNCTION public.tp_touch_updated_at();

-- ----------------------------------------------------------------------------
-- 2. products (integer VND BIGINT with CHECK >= 0)
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.products (
    id              TEXT PRIMARY KEY,
    tenant_id       TEXT NOT NULL REFERENCES public.tenants(id) ON DELETE CASCADE,
    merchant_id     TEXT NOT NULL REFERENCES public.merchants(id) ON DELETE CASCADE,
    sku             TEXT NOT NULL,
    name            TEXT NOT NULL,
    category        TEXT NOT NULL,
    description     TEXT NOT NULL DEFAULT '',
    unit_price_vnd  BIGINT NOT NULL CHECK (unit_price_vnd >= 0),
    fee_vnd         BIGINT NOT NULL DEFAULT 0 CHECK (fee_vnd >= 0),
    stock_qty       INTEGER NOT NULL DEFAULT 0 CHECK (stock_qty >= 0),
    currency        TEXT NOT NULL DEFAULT 'VND' CHECK (currency = 'VND'),
    source_uri      TEXT NOT NULL,
    version         INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1),
    is_active       BOOLEAN NOT NULL DEFAULT TRUE,
    metadata        JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (tenant_id, merchant_id, sku)
);

CREATE INDEX IF NOT EXISTS idx_products_tenant_active
    ON public.products (tenant_id, is_active, category);

CREATE TRIGGER trg_products_updated_at
    BEFORE UPDATE ON public.products
    FOR EACH ROW EXECUTE FUNCTION public.tp_touch_updated_at();

-- ----------------------------------------------------------------------------
-- 3. quotes (immutable server-computed snapshot with expiry)
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.quotes (
    id              TEXT PRIMARY KEY,
    tenant_id       TEXT NOT NULL REFERENCES public.tenants(id) ON DELETE CASCADE,
    merchant_id     TEXT NOT NULL REFERENCES public.merchants(id) ON DELETE CASCADE,
    product_id      TEXT NOT NULL REFERENCES public.products(id) ON DELETE CASCADE,
    sku             TEXT NOT NULL,
    quantity        INTEGER NOT NULL DEFAULT 1 CHECK (quantity >= 1),
    unit_price_vnd  BIGINT NOT NULL CHECK (unit_price_vnd >= 0),
    fee_vnd         BIGINT NOT NULL DEFAULT 0 CHECK (fee_vnd >= 0),
    total_vnd       BIGINT NOT NULL CHECK (total_vnd = unit_price_vnd * quantity + fee_vnd AND total_vnd >= 0),
    currency        TEXT NOT NULL DEFAULT 'VND' CHECK (currency = 'VND'),
    quote_version   INTEGER NOT NULL DEFAULT 1 CHECK (quote_version >= 1),
    source_type     TEXT NOT NULL DEFAULT 'merchant_catalog',
    source_uri      TEXT NOT NULL,
    expires_at      TIMESTAMPTZ NOT NULL,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_quotes_tenant_product
    ON public.quotes (tenant_id, product_id, expires_at DESC);

-- ----------------------------------------------------------------------------
-- 4. orders (versioned CAS + unique idempotency key)
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.orders (
    id               TEXT PRIMARY KEY,
    tenant_id        TEXT NOT NULL REFERENCES public.tenants(id) ON DELETE CASCADE,
    buyer_user_id    TEXT NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
    merchant_id      TEXT NOT NULL REFERENCES public.merchants(id) ON DELETE CASCADE,
    quote_id         TEXT REFERENCES public.quotes(id) ON DELETE SET NULL,
    quote_version    INTEGER NOT NULL DEFAULT 1 CHECK (quote_version >= 1),
    quote_snapshot   JSONB NOT NULL DEFAULT '{}'::jsonb,
    subtotal_vnd     BIGINT NOT NULL CHECK (subtotal_vnd >= 0),
    fee_vnd          BIGINT NOT NULL DEFAULT 0 CHECK (fee_vnd >= 0),
    total_vnd        BIGINT NOT NULL CHECK (total_vnd = subtotal_vnd + fee_vnd AND total_vnd >= 0),
    currency         TEXT NOT NULL DEFAULT 'VND' CHECK (currency = 'VND'),
    status           TEXT NOT NULL CHECK (
        status IN (
            'DRAFT',
            'CONFIRMED',
            'PAYMENT_PENDING',
            'PAID',
            'FULFILLED',
            'CANCELLED',
            'FAILED'
        )
    ),
    version          INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1),
    idempotency_key  TEXT,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (tenant_id, buyer_user_id, idempotency_key)
);

CREATE INDEX IF NOT EXISTS idx_orders_tenant_buyer_status
    ON public.orders (tenant_id, buyer_user_id, status, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_orders_tenant_merchant_status
    ON public.orders (tenant_id, merchant_id, status, created_at DESC);

CREATE TRIGGER trg_orders_updated_at
    BEFORE UPDATE ON public.orders
    FOR EACH ROW EXECUTE FUNCTION public.tp_touch_updated_at();

-- ----------------------------------------------------------------------------
-- 5. order_items
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.order_items (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    order_id        TEXT NOT NULL REFERENCES public.orders(id) ON DELETE CASCADE,
    tenant_id       TEXT NOT NULL REFERENCES public.tenants(id) ON DELETE CASCADE,
    product_id      TEXT NOT NULL REFERENCES public.products(id) ON DELETE RESTRICT,
    sku             TEXT NOT NULL,
    product_name    TEXT NOT NULL,
    quantity        INTEGER NOT NULL CHECK (quantity >= 1),
    unit_price_vnd  BIGINT NOT NULL CHECK (unit_price_vnd >= 0),
    line_total_vnd  BIGINT NOT NULL CHECK (line_total_vnd = unit_price_vnd * quantity AND line_total_vnd >= 0),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_order_items_order
    ON public.order_items (order_id);

-- ----------------------------------------------------------------------------
-- 6. tasks (Personal Assistant)
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.tasks (
    id               TEXT PRIMARY KEY,
    tenant_id        TEXT NOT NULL REFERENCES public.tenants(id) ON DELETE CASCADE,
    user_id          TEXT NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
    title            TEXT NOT NULL,
    description      TEXT NOT NULL DEFAULT '',
    status           TEXT NOT NULL CHECK (status IN ('DRAFT', 'CONFIRMED', 'COMPLETED', 'CANCELLED')),
    due_at           TIMESTAMPTZ,
    timezone         TEXT NOT NULL DEFAULT 'Asia/Ho_Chi_Minh',
    source_order_id  TEXT REFERENCES public.orders(id) ON DELETE SET NULL,
    version          INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1),
    idempotency_key  TEXT,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (tenant_id, user_id, idempotency_key)
);

CREATE INDEX IF NOT EXISTS idx_tasks_tenant_user_due
    ON public.tasks (tenant_id, user_id, status, due_at ASC);

CREATE TRIGGER trg_tasks_updated_at
    BEFORE UPDATE ON public.tasks
    FOR EACH ROW EXECUTE FUNCTION public.tp_touch_updated_at();

-- ----------------------------------------------------------------------------
-- 7. reminders (with business-key deduplication for paid-order reminders)
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.reminders (
    id               TEXT PRIMARY KEY,
    tenant_id        TEXT NOT NULL REFERENCES public.tenants(id) ON DELETE CASCADE,
    user_id          TEXT NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
    task_id          TEXT REFERENCES public.tasks(id) ON DELETE SET NULL,
    order_id         TEXT REFERENCES public.orders(id) ON DELETE SET NULL,
    business_key     TEXT,
    title            TEXT NOT NULL,
    remind_at        TIMESTAMPTZ NOT NULL,
    timezone         TEXT NOT NULL DEFAULT 'Asia/Ho_Chi_Minh',
    status           TEXT NOT NULL CHECK (status IN ('SCHEDULED', 'SENT', 'CANCELLED')),
    idempotency_key  TEXT,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (tenant_id, user_id, business_key),
    UNIQUE (tenant_id, user_id, idempotency_key)
);

CREATE INDEX IF NOT EXISTS idx_reminders_tenant_user_at
    ON public.reminders (tenant_id, user_id, status, remind_at ASC);

CREATE TRIGGER trg_reminders_updated_at
    BEFORE UPDATE ON public.reminders
    FOR EACH ROW EXECUTE FUNCTION public.tp_touch_updated_at();

-- ----------------------------------------------------------------------------
-- 8. media_assets (24h retention, private user scope)
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.media_assets (
    id                   TEXT PRIMARY KEY,
    tenant_id            TEXT NOT NULL REFERENCES public.tenants(id) ON DELETE CASCADE,
    user_id              TEXT NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
    media_type           TEXT NOT NULL CHECK (media_type IN ('audio', 'image', 'qr')),
    mime_type            TEXT NOT NULL,
    storage_path         TEXT NOT NULL,
    byte_size            BIGINT NOT NULL CHECK (byte_size >= 0),
    duration_seconds     NUMERIC(8,2) CHECK (duration_seconds IS NULL OR duration_seconds >= 0),
    sha256_hash          TEXT NOT NULL,
    consent_recorded_at  TIMESTAMPTZ NOT NULL,
    expires_at           TIMESTAMPTZ NOT NULL,
    deleted_at           TIMESTAMPTZ,
    created_at           TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_media_assets_tenant_user_exp
    ON public.media_assets (tenant_id, user_id, expires_at DESC)
    WHERE deleted_at IS NULL;

-- ----------------------------------------------------------------------------
-- 9. extracted_fields (STT/OCR/QR outputs with provenance + human edit)
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.extracted_fields (
    id                    UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    media_id              TEXT NOT NULL REFERENCES public.media_assets(id) ON DELETE CASCADE,
    tenant_id             TEXT NOT NULL REFERENCES public.tenants(id) ON DELETE CASCADE,
    user_id               TEXT NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
    field_name            TEXT NOT NULL,
    field_value           TEXT NOT NULL,
    amount_vnd            BIGINT CHECK (amount_vnd IS NULL OR amount_vnd >= 0),
    confidence            DOUBLE PRECISION NOT NULL CHECK (confidence >= 0.0 AND confidence <= 1.0),
    provenance            TEXT NOT NULL,
    user_corrected_value  TEXT,
    reviewed_at           TIMESTAMPTZ,
    created_at            TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_extracted_fields_media
    ON public.extracted_fields (media_id);

-- ----------------------------------------------------------------------------
-- 10. idempotency_records
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.idempotency_records (
    id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id        TEXT NOT NULL REFERENCES public.tenants(id) ON DELETE CASCADE,
    user_id          TEXT NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
    scope            TEXT NOT NULL,
    idempotency_key  TEXT NOT NULL,
    request_hash     TEXT NOT NULL,
    response_status  INTEGER NOT NULL,
    response_body    JSONB NOT NULL,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    expires_at       TIMESTAMPTZ NOT NULL,
    UNIQUE (tenant_id, user_id, scope, idempotency_key)
);

-- ----------------------------------------------------------------------------
-- Row-Level Security (RLS)
-- ----------------------------------------------------------------------------
ALTER TABLE public.merchants ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.products ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.quotes ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.orders ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.order_items ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.tasks ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.reminders ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.media_assets ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.extracted_fields ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.idempotency_records ENABLE ROW LEVEL SECURITY;

-- merchants, products, quotes: strict tenant isolation
CREATE POLICY merchants_tenant_read ON public.merchants
    FOR SELECT USING (tenant_id = public.tp_current_tenant_id());

CREATE POLICY merchants_owner_write ON public.merchants
    FOR ALL
    USING (tenant_id = public.tp_current_tenant_id() AND owner_user_id = public.tp_current_user_id())
    WITH CHECK (tenant_id = public.tp_current_tenant_id() AND owner_user_id = public.tp_current_user_id());

CREATE POLICY products_tenant_read ON public.products
    FOR SELECT USING (tenant_id = public.tp_current_tenant_id());

CREATE POLICY products_merchant_write ON public.products
    FOR ALL
    USING (
        tenant_id = public.tp_current_tenant_id()
        AND EXISTS (
            SELECT 1 FROM public.merchants m
            WHERE m.id = products.merchant_id
              AND m.tenant_id = public.tp_current_tenant_id()
              AND m.owner_user_id = public.tp_current_user_id()
        )
    )
    WITH CHECK (
        tenant_id = public.tp_current_tenant_id()
        AND EXISTS (
            SELECT 1 FROM public.merchants m
            WHERE m.id = products.merchant_id
              AND m.tenant_id = public.tp_current_tenant_id()
              AND m.owner_user_id = public.tp_current_user_id()
        )
    );

CREATE POLICY quotes_tenant_all ON public.quotes
    FOR ALL
    USING (tenant_id = public.tp_current_tenant_id())
    WITH CHECK (tenant_id = public.tp_current_tenant_id());

-- orders & order_items: buyer OR merchant owner within same tenant
CREATE POLICY orders_scoped_access ON public.orders
    FOR ALL
    USING (
        tenant_id = public.tp_current_tenant_id()
        AND (
            buyer_user_id = public.tp_current_user_id()
            OR EXISTS (
                SELECT 1 FROM public.merchants m
                WHERE m.id = orders.merchant_id
                  AND m.tenant_id = public.tp_current_tenant_id()
                  AND m.owner_user_id = public.tp_current_user_id()
            )
        )
    )
    WITH CHECK (
        tenant_id = public.tp_current_tenant_id()
        AND (
            buyer_user_id = public.tp_current_user_id()
            OR EXISTS (
                SELECT 1 FROM public.merchants m
                WHERE m.id = orders.merchant_id
                  AND m.tenant_id = public.tp_current_tenant_id()
                  AND m.owner_user_id = public.tp_current_user_id()
            )
        )
    );

CREATE POLICY order_items_scoped_access ON public.order_items
    FOR ALL
    USING (
        tenant_id = public.tp_current_tenant_id()
        AND EXISTS (
            SELECT 1 FROM public.orders o
            WHERE o.id = order_items.order_id
              AND o.tenant_id = public.tp_current_tenant_id()
              AND (
                  o.buyer_user_id = public.tp_current_user_id()
                  OR EXISTS (
                      SELECT 1 FROM public.merchants m
                      WHERE m.id = o.merchant_id
                        AND m.owner_user_id = public.tp_current_user_id()
                  )
              )
        )
    )
    WITH CHECK (tenant_id = public.tp_current_tenant_id());

-- tasks & reminders: strict tenant + user owner
CREATE POLICY tasks_own_all ON public.tasks
    FOR ALL
    USING (tenant_id = public.tp_current_tenant_id() AND user_id = public.tp_current_user_id())
    WITH CHECK (tenant_id = public.tp_current_tenant_id() AND user_id = public.tp_current_user_id());

CREATE POLICY reminders_own_all ON public.reminders
    FOR ALL
    USING (tenant_id = public.tp_current_tenant_id() AND user_id = public.tp_current_user_id())
    WITH CHECK (tenant_id = public.tp_current_tenant_id() AND user_id = public.tp_current_user_id());

-- media_assets & extracted_fields: strict tenant + user + non-expired/non-deleted read
CREATE POLICY media_assets_own_read ON public.media_assets
    FOR SELECT USING (
        tenant_id = public.tp_current_tenant_id()
        AND user_id = public.tp_current_user_id()
        AND deleted_at IS NULL
        AND expires_at > NOW()
    );

CREATE POLICY media_assets_own_write ON public.media_assets
    FOR INSERT
    WITH CHECK (tenant_id = public.tp_current_tenant_id() AND user_id = public.tp_current_user_id());

CREATE POLICY media_assets_own_update ON public.media_assets
    FOR UPDATE
    USING (tenant_id = public.tp_current_tenant_id() AND user_id = public.tp_current_user_id())
    WITH CHECK (tenant_id = public.tp_current_tenant_id() AND user_id = public.tp_current_user_id());

CREATE POLICY extracted_fields_own_all ON public.extracted_fields
    FOR ALL
    USING (tenant_id = public.tp_current_tenant_id() AND user_id = public.tp_current_user_id())
    WITH CHECK (tenant_id = public.tp_current_tenant_id() AND user_id = public.tp_current_user_id());

-- idempotency_records: strict tenant + user
CREATE POLICY idempotency_own_all ON public.idempotency_records
    FOR ALL
    USING (tenant_id = public.tp_current_tenant_id() AND user_id = public.tp_current_user_id())
    WITH CHECK (tenant_id = public.tp_current_tenant_id() AND user_id = public.tp_current_user_id());


-- >>> END FILE: 0050_m2_catalog_orders_tasks_media.sql <<<


-- >>> START FILE: 0099_m2_finance_readonly_stub_view.sql <<<

-- ============================================================================
-- Migration: 0099_m2_finance_readonly_stub_view.sql
-- Owner:     M2 / Storage Lead (db-storage-lead / A03)
-- Scope:     M2 Read-Only Contract against M3 (0100+) budgets & ledger_entries
-- Range:     0050-0099 (M2)
-- ============================================================================
--
-- CONTRACT DOCUMENTATION (M2 -> M3 0100+):
-- Member 3 owns migrations 0100+ including:
--   - public.budgets (
--       id, tenant_id, user_id, month_key, budget_vnd BIGINT,
--       reserved_vnd BIGINT, per_tx_cap_vnd BIGINT, currency TEXT, updated_at TIMESTAMPTZ
--     )
--   - public.ledger_entries (
--       id, tenant_id, user_id, month_key, category, amount_vnd BIGINT,
--       currency TEXT, payment_id, order_id, status, occurred_at TIMESTAMPTZ
--     )
--
-- M2 Finance Assistant ONLY reads summary/affordability data and NEVER mutates
-- budgets, reservations, or ledger_entries directly.
--
-- When M3's 0100+ tables are not yet applied, this migration exposes a zero-row
-- typed stub view `public.v_m2_finance_summary` so M2 migrations run cleanly on
-- a fresh M1+M2 database without referencing non-existent tables. Once M3
-- creates `public.budgets` and `public.ledger_entries`, re-running this view
-- definition (or M3's view upgrade) binds directly to M3's authoritative tables.
-- ============================================================================

DO $$
BEGIN
    IF to_regclass('public.budgets') IS NOT NULL
       AND to_regclass('public.ledger_entries') IS NOT NULL THEN
        EXECUTE $view$
            CREATE OR REPLACE VIEW public.v_m2_finance_summary
            WITH (security_invoker = true) AS
            SELECT
                b.tenant_id::TEXT AS tenant_id,
                b.user_id::TEXT AS user_id,
                b.month_key::TEXT AS month_key,
                b.budget_vnd::BIGINT AS budget_vnd,
                COALESCE(
                    SUM(
                        CASE
                            WHEN l.status = 'POSTED' THEN l.amount_vnd
                            ELSE 0
                        END
                    ),
                    0
                )::BIGINT AS spent_vnd,
                b.reserved_vnd::BIGINT AS reserved_vnd,
                GREATEST(
                    b.budget_vnd
                    - COALESCE(
                        SUM(
                            CASE
                                WHEN l.status = 'POSTED' THEN l.amount_vnd
                                ELSE 0
                            END
                        ),
                        0
                    )
                    - b.reserved_vnd,
                    0
                )::BIGINT AS available_vnd,
                b.per_tx_cap_vnd::BIGINT AS per_tx_cap_vnd,
                b.currency::TEXT AS currency,
                GREATEST(b.updated_at, COALESCE(MAX(l.occurred_at), b.updated_at)) AS data_timestamp
            FROM public.budgets b
            LEFT JOIN public.ledger_entries l
                ON l.tenant_id = b.tenant_id
               AND l.user_id = b.user_id
               AND l.month_key = b.month_key
            GROUP BY
                b.tenant_id,
                b.user_id,
                b.month_key,
                b.budget_vnd,
                b.reserved_vnd,
                b.per_tx_cap_vnd,
                b.currency,
                b.updated_at;
        $view$;
    ELSE
        EXECUTE $stub$
            CREATE OR REPLACE VIEW public.v_m2_finance_summary AS
            SELECT
                NULL::TEXT AS tenant_id,
                NULL::TEXT AS user_id,
                NULL::TEXT AS month_key,
                0::BIGINT AS budget_vnd,
                0::BIGINT AS spent_vnd,
                0::BIGINT AS reserved_vnd,
                0::BIGINT AS available_vnd,
                0::BIGINT AS per_tx_cap_vnd,
                'VND'::TEXT AS currency,
                NOW() AS data_timestamp
            WHERE FALSE;
        $stub$;
    END IF;
END;
$$;

COMMENT ON VIEW public.v_m2_finance_summary IS
    'M2 read-only finance summary contract against M3 (0100+) budgets & ledger_entries. Returns zero-row typed stub until M3 tables exist.';


-- >>> END FILE: 0099_m2_finance_readonly_stub_view.sql <<<


-- >>> START FILE: seed.sql <<<

-- ============================================================================
-- Seed:   supabase/seed.sql
-- Owner:  db-storage-lead (A03)
-- Scope:  Idempotent deterministic seed for Tenant A & Tenant B (M1 + M2)
-- Notes:  - Zero real credentials or live payment keys.
--         - Matches PLAN.md v2.0 worked_example numbers and catalog SKUs.
-- ============================================================================

BEGIN;

-- ----------------------------------------------------------------------------
-- 1. Tenants
-- ----------------------------------------------------------------------------
INSERT INTO public.tenants (id, slug, name, locale, status)
VALUES
    ('tenant-a', 'tenant-a', 'TrustPay Demo Workspace (Tenant A)', 'vi-VN', 'active'),
    ('tenant-b', 'tenant-b', 'Isolated Competitor Workspace (Tenant B)', 'vi-VN', 'active')
ON CONFLICT (id) DO UPDATE SET
    slug = EXCLUDED.slug,
    name = EXCLUDED.name,
    locale = EXCLUDED.locale,
    status = EXCLUDED.status;

-- ----------------------------------------------------------------------------
-- 2. Profiles (deterministic synthetic demo personas)
-- ----------------------------------------------------------------------------
INSERT INTO public.profiles (id, email, display_name, locale, timezone)
VALUES
    ('user-a-personal', 'personal-a@demo.trustpay.local', 'Minh Nguyen (Personal A)', 'vi-VN', 'Asia/Ho_Chi_Minh'),
    ('user-a-merchant', 'merchant-a@demo.trustpay.local', 'TechShop Owner (Merchant A)', 'vi-VN', 'Asia/Ho_Chi_Minh'),
    ('user-a-reviewer', 'reviewer-a@demo.trustpay.local', 'Guardian Reviewer (Read-Only A)', 'vi-VN', 'Asia/Ho_Chi_Minh'),
    ('user-a-empty', 'empty-a@demo.trustpay.local', 'Lan Tran (Empty Ledger A)', 'vi-VN', 'Asia/Ho_Chi_Minh'),
    ('user-b-personal', 'personal-b@demo.trustpay.local', 'User B (Isolated Tenant B)', 'vi-VN', 'Asia/Ho_Chi_Minh')
ON CONFLICT (id) DO UPDATE SET
    email = EXCLUDED.email,
    display_name = EXCLUDED.display_name,
    locale = EXCLUDED.locale,
    timezone = EXCLUDED.timezone;

-- ----------------------------------------------------------------------------
-- 3. Memberships
-- ----------------------------------------------------------------------------
INSERT INTO public.memberships (tenant_id, user_id, role, status)
VALUES
    ('tenant-a', 'user-a-personal', 'personal', 'active'),
    ('tenant-a', 'user-a-merchant', 'merchant', 'active'),
    ('tenant-a', 'user-a-reviewer', 'reviewer', 'active'),
    ('tenant-a', 'user-a-empty', 'personal', 'active'),
    ('tenant-b', 'user-b-personal', 'personal', 'active')
ON CONFLICT (tenant_id, user_id) DO UPDATE SET
    role = EXCLUDED.role,
    status = EXCLUDED.status;

-- ----------------------------------------------------------------------------
-- 4. Merchants
-- ----------------------------------------------------------------------------
INSERT INTO public.merchants (id, tenant_id, owner_user_id, display_name, masked_account_ref, status, verified)
VALUES
    ('merchant-a-techshop', 'tenant-a', 'user-a-merchant', 'TechShop VN (Demo)', 'DEMO-TECHSHOP-***88', 'active', TRUE),
    ('merchant-b-other', 'tenant-b', 'user-b-personal', 'OtherShop B (Isolated)', 'DEMO-OTHERB-***99', 'active', TRUE)
ON CONFLICT (id) DO UPDATE SET
    tenant_id = EXCLUDED.tenant_id,
    owner_user_id = EXCLUDED.owner_user_id,
    display_name = EXCLUDED.display_name,
    masked_account_ref = EXCLUDED.masked_account_ref,
    status = EXCLUDED.status,
    verified = EXCLUDED.verified;

-- ----------------------------------------------------------------------------
-- 5. Products (exact PLAN.md v2.0 VND integer figures)
-- ----------------------------------------------------------------------------
INSERT INTO public.products (
    id, tenant_id, merchant_id, sku, name, category, description,
    unit_price_vnd, fee_vnd, stock_qty, currency, source_uri, version, is_active, metadata
)
VALUES
    (
        'prod-kb-mech-01', 'tenant-a', 'merchant-a-techshop', 'KB-MECH-01',
        'Bàn phím cơ Keychron K2 Demo', 'keyboard',
        'Bàn phím cơ không dây 75%, switch nâu gõ êm, hỗ trợ macOS/Windows, bảo hành 12 tháng.',
        1200000, 30000, 12, 'VND',
        'catalog://tenant-a/merchant-a-techshop/KB-MECH-01', 1, TRUE,
        '{"warranty_months": 12, "switch": "brown", "layout": "75%"}'::jsonb
    ),
    (
        'prod-kb-pro-02', 'tenant-a', 'merchant-a-techshop', 'KB-PRO-02',
        'Bàn phím cơ Pro Aluminum Demo', 'keyboard',
        'Bàn phím cơ khung nhôm CNC gasket-mount, hot-swap, có màn hình OLED.',
        1450000, 60000, 5, 'VND',
        'catalog://tenant-a/merchant-a-techshop/KB-PRO-02', 1, TRUE,
        '{"warranty_months": 24, "switch": "linear", "layout": "75%", "note": "total 1,510,000 exceeds 1.5M per-tx cap"}'::jsonb
    ),
    (
        'prod-kb-compact-03', 'tenant-a', 'merchant-a-techshop', 'KB-COMPACT-03',
        'Bàn phím cơ Compact 65% Demo', 'keyboard',
        'Bàn phím cơ nhỏ gọn 65%, keycap PBT double-shot, kết nối Type-C.',
        890000, 25000, 20, 'VND',
        'catalog://tenant-a/merchant-a-techshop/KB-COMPACT-03', 1, TRUE,
        '{"warranty_months": 12, "switch": "red", "layout": "65%"}'::jsonb
    ),
    (
        'prod-mouse-01', 'tenant-a', 'merchant-a-techshop', 'MOUSE-01',
        'Chuột công thái học Wireless Demo', 'mouse',
        'Chuột không dây êm nhẹ, pin 60 ngày, phù hợp văn phòng.',
        450000, 20000, 30, 'VND',
        'catalog://tenant-a/merchant-a-techshop/MOUSE-01', 1, TRUE,
        '{"warranty_months": 12, "dpi": 4000}'::jsonb
    ),
    (
        'prod-secret-b-item', 'tenant-b', 'merchant-b-other', 'SECRET-B-ITEM',
        'Sản phẩm nội bộ Tenant B', 'internal',
        'Mặt hàng riêng tư chỉ dành cho Tenant B để kiểm tra cách ly đa tenant.',
        999000, 10000, 3, 'VND',
        'catalog://tenant-b/merchant-b-other/SECRET-B-ITEM', 1, TRUE,
        '{"confidential_tenant": "tenant-b"}'::jsonb
    )
ON CONFLICT (id) DO UPDATE SET
    name = EXCLUDED.name,
    category = EXCLUDED.category,
    description = EXCLUDED.description,
    unit_price_vnd = EXCLUDED.unit_price_vnd,
    fee_vnd = EXCLUDED.fee_vnd,
    stock_qty = EXCLUDED.stock_qty,
    source_uri = EXCLUDED.source_uri,
    version = EXCLUDED.version,
    is_active = EXCLUDED.is_active,
    metadata = EXCLUDED.metadata;

-- ----------------------------------------------------------------------------
-- 6. Deterministic Quotes
-- ----------------------------------------------------------------------------
INSERT INTO public.quotes (
    id, tenant_id, merchant_id, product_id, sku, quantity,
    unit_price_vnd, fee_vnd, total_vnd, currency, quote_version,
    source_type, source_uri, expires_at
)
VALUES
    (
        'quote-a-kb-mech-01', 'tenant-a', 'merchant-a-techshop', 'prod-kb-mech-01', 'KB-MECH-01', 1,
        1200000, 30000, 1230000, 'VND', 1,
        'merchant_catalog', 'catalog://tenant-a/merchant-a-techshop/KB-MECH-01',
        TIMESTAMPTZ '2026-12-31T23:59:59+07:00'
    ),
    (
        'quote-a-kb-pro-02', 'tenant-a', 'merchant-a-techshop', 'prod-kb-pro-02', 'KB-PRO-02', 1,
        1450000, 60000, 1510000, 'VND', 1,
        'merchant_catalog', 'catalog://tenant-a/merchant-a-techshop/KB-PRO-02',
        TIMESTAMPTZ '2026-12-31T23:59:59+07:00'
    ),
    (
        'quote-a-kb-compact-03', 'tenant-a', 'merchant-a-techshop', 'prod-kb-compact-03', 'KB-COMPACT-03', 1,
        890000, 25000, 915000, 'VND', 1,
        'merchant_catalog', 'catalog://tenant-a/merchant-a-techshop/KB-COMPACT-03',
        TIMESTAMPTZ '2026-12-31T23:59:59+07:00'
    ),
    (
        'quote-a-mouse-01', 'tenant-a', 'merchant-a-techshop', 'prod-mouse-01', 'MOUSE-01', 1,
        450000, 20000, 470000, 'VND', 1,
        'merchant_catalog', 'catalog://tenant-a/merchant-a-techshop/MOUSE-01',
        TIMESTAMPTZ '2026-12-31T23:59:59+07:00'
    ),
    (
        'quote-b-secret-01', 'tenant-b', 'merchant-b-other', 'prod-secret-b-item', 'SECRET-B-ITEM', 1,
        999000, 10000, 1009000, 'VND', 1,
        'merchant_catalog', 'catalog://tenant-b/merchant-b-other/SECRET-B-ITEM',
        TIMESTAMPTZ '2026-12-31T23:59:59+07:00'
    )
ON CONFLICT (id) DO UPDATE SET
    unit_price_vnd = EXCLUDED.unit_price_vnd,
    fee_vnd = EXCLUDED.fee_vnd,
    total_vnd = EXCLUDED.total_vnd,
    quote_version = EXCLUDED.quote_version,
    expires_at = EXCLUDED.expires_at;

-- ----------------------------------------------------------------------------
-- 7. Initial Knowledge Documents Metadata (chunks & embeddings loaded via seed_data.py)
-- ----------------------------------------------------------------------------
INSERT INTO public.knowledge_documents (
    id, tenant_id, owner_id, namespace, visibility, source_uri, source_type,
    trust_class, title, locale, content_hash, version, is_latest, status, corpus_source, metadata
)
VALUES
    (
        'doc-public-safety-faq-v1', 'tenant-a', 'user-a-reviewer', 'public_faq', 'public',
        'kb://public/safety-faq-v1', 'policy_faq', 'TRUSTED_INTERNAL',
        'Chính sách an toàn thanh toán & xác nhận giao dịch TrustPay AI', 'vi-VN',
        'sha256:seed-public-safety-faq-v1', 1, TRUE, 'active', 'synthetic',
        '{"topic": "payment_safety", "requires_explicit_approval": true}'::jsonb
    ),
    (
        'doc-a-techshop-policy-v1', 'tenant-a', 'user-a-merchant', 'merchant_catalog', 'tenant',
        'kb://tenant-a/techshop/return-shipping-v1', 'merchant_policy', 'TRUSTED_INTERNAL',
        'Chính sách giao hàng & đổi trả TechShop VN', 'vi-VN',
        'sha256:seed-a-techshop-policy-v1', 1, TRUE, 'active', 'synthetic',
        '{"merchant_id": "merchant-a-techshop", "shipping_sla_days": 2}'::jsonb
    ),
    (
        'doc-a-finance-edu-v1', 'tenant-a', 'user-a-personal', 'personal_finance_edu', 'public',
        'kb://public/personal-finance-50-30-20', 'education_guide', 'TRUSTED_INTERNAL',
        'Hướng dẫn quản lý ngân sách cá nhân theo tháng', 'vi-VN',
        'sha256:seed-a-finance-edu-v1', 1, TRUE, 'active', 'synthetic',
        '{"topic": "budgeting"}'::jsonb
    ),
    (
        'doc-b-confidential-v1', 'tenant-b', 'user-b-personal', 'private_user', 'private',
        'kb://tenant-b/private/secret-policy-v1', 'private_doc', 'TRUSTED_INTERNAL',
        'Tài liệu nội bộ riêng tư Tenant B', 'vi-VN',
        'sha256:seed-b-confidential-v1', 1, TRUE, 'active', 'synthetic',
        '{"canary": "TENANT_B_SECRET_CANARY"}'::jsonb
    )
ON CONFLICT (id) DO UPDATE SET
    title = EXCLUDED.title,
    content_hash = EXCLUDED.content_hash,
    version = EXCLUDED.version,
    is_latest = EXCLUDED.is_latest,
    status = EXCLUDED.status,
    metadata = EXCLUDED.metadata;

COMMIT;


-- >>> END FILE: seed.sql <<<
