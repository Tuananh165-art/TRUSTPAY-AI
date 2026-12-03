-- M1/M2 application role. Provision LOGIN credentials separately via a secret store.
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'trustpay_runtime') THEN
        EXECUTE 'CREATE ROLE trustpay_runtime LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOBYPASSRLS';
    END IF;
END;
$$;

COMMENT ON ROLE trustpay_runtime IS 'M1/M2 application role; set LOGIN password separately via a secret store.';

DO $$
BEGIN
    EXECUTE format('GRANT CONNECT ON DATABASE %I TO trustpay_runtime', current_database());
END;
$$;

GRANT USAGE ON SCHEMA public TO trustpay_runtime;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE
    public.tenants,
    public.profiles,
    public.memberships,
    public.conversations,
    public.messages,
    public.checkpoints,
    public.agent_runs,
    public.agent_steps,
    public.knowledge_documents,
    public.knowledge_chunks,
    public.user_memories
TO trustpay_runtime;

GRANT EXECUTE ON FUNCTION public.tp_current_tenant_id() TO trustpay_runtime;
GRANT EXECUTE ON FUNCTION public.tp_current_user_id() TO trustpay_runtime;
GRANT EXECUTE ON FUNCTION public.match_knowledge_chunks_hybrid(TEXT, vector, TEXT, TEXT, TEXT[], BOOLEAN, INTEGER, INTEGER, INTEGER, INTEGER) TO trustpay_runtime;
