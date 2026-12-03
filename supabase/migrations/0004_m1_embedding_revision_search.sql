-- Migration: 0004_m1_embedding_revision_search.sql
-- Replace dense search with a pre-ranking embedding-revision filter.
-- The legacy function remains unavailable to the runtime role.

REVOKE ALL ON FUNCTION public.match_knowledge_chunks_hybrid(TEXT, vector, TEXT, TEXT, TEXT[], BOOLEAN, INTEGER, INTEGER, INTEGER, INTEGER) FROM PUBLIC, trustpay_runtime;

CREATE OR REPLACE FUNCTION public.match_knowledge_chunks_hybrid_revision(
    query_text        TEXT,
    query_embedding   vector(768),
    p_tenant_id       TEXT,
    p_user_id         TEXT,
    p_namespaces      TEXT[] DEFAULT NULL,
    p_include_public  BOOLEAN DEFAULT TRUE,
    p_dense_top_k     INTEGER DEFAULT 20,
    p_sparse_top_k    INTEGER DEFAULT 20,
    p_rrf_k           INTEGER DEFAULT 60,
    p_limit           INTEGER DEFAULT 20,
    p_embedding_revision TEXT DEFAULT NULL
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
      AND (p_embedding_revision IS NULL OR c.embedding_model = p_embedding_revision)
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

REVOKE ALL ON FUNCTION public.match_knowledge_chunks_hybrid_revision(TEXT, vector, TEXT, TEXT, TEXT[], BOOLEAN, INTEGER, INTEGER, INTEGER, INTEGER, TEXT) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.match_knowledge_chunks_hybrid_revision(TEXT, vector, TEXT, TEXT, TEXT[], BOOLEAN, INTEGER, INTEGER, INTEGER, INTEGER, TEXT) TO trustpay_runtime;
