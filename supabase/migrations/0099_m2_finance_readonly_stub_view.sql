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

GRANT SELECT ON TABLE public.v_m2_finance_summary TO trustpay_runtime;
