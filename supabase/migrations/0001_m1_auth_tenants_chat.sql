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
