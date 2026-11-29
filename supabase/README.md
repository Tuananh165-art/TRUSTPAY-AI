# TRUSTPAY AI — Supabase & PostgreSQL Migration Contract

**Owner:** M1 (`db-storage-lead` / A03)  
**Scope:** M1 + M2 Schema, Row-Level Security (RLS), Hybrid RAG (`pgvector` + `unaccent` + FTS), and Deterministic Seed.

---

## 1. Migration Ordering Contract

All SQL migrations under `supabase/migrations/` follow strict numeric range ownership so M1, M2, and M3 (`AgentPay Guardian`) never collide:

| Range | Owner | Scope | Files |
|---|---|---|---|
| `0001–0049` | **M1** (AI Platform & RAG) | Auth/Tenants, Profiles, Memberships, Conversations, Messages, Checkpoints, Agent Runs/Steps, Knowledge Documents/Chunks (`vector(768)` + dual `tsvector`), User Memories, Hybrid Search RPC | `0001_m1_auth_tenants_chat.sql`, `0002_m1_knowledge_rag_memory.sql` |
| `0050–0099` | **M2** (Domain Assistants & Media) | Merchants, Products, Quotes, Orders, Order Items, Tasks, Reminders, Media Assets, Extracted Fields, Idempotency Records, M2 Finance Read-Only Stub View | `0050_m2_catalog_orders_tasks_media.sql`, `0099_m2_finance_readonly_stub_view.sql` |
| `0100+` | **RESERVED FOR M3 (`AgentPay Guardian`)** | `budgets`, `ledger_entries`, `agent_registry`, `authorization_records`, `payment_proposals`, `approvals`, `risk_assessments`, `policy_decisions`, `payment_intents`, `budget_reservations`, `provider_events`, `outbox_events`, `audit_events` | **DO NOT CREATE `0100+` IN M1/M2** |

---

## 2. Core Invariants

1. **Integer VND Only:** Every monetary column uses `BIGINT` with `CHECK (col >= 0)` and `currency TEXT NOT NULL DEFAULT 'VND' CHECK (currency = 'VND')`. No `FLOAT`/`REAL`/`NUMERIC` for money amounts.
2. **Tenant & User Isolation (RLS):** Every tenant/user-scoped table enables Row-Level Security. Session context resolves from `app.current_tenant_id` / `app.current_user_id` (`SET LOCAL`) or Supabase JWT claims (`request.jwt.claims`).
3. **ACL Inside SQL Retrieval:** `match_knowledge_chunks_hybrid` is `SECURITY INVOKER` and applies tenant, visibility (`public` / `tenant` / `private`), `is_latest`, and `status = 'active'` filters inside the base CTE before dense/sparse scoring and RRF fusion.
4. **Timezone Discipline:** All timestamps are stored in UTC (`TIMESTAMPTZ`). User-facing timezone preferences default to `'Asia/Ho_Chi_Minh'`.
5. **Vietnamese FTS + Vector Search:** `knowledge_chunks` maintains both accent-preserving `content_tsv` (`to_tsvector('simple', content)`) and accent-stripped `content_unaccent_tsv` (`to_tsvector('simple', unaccent(content))` via trigger) alongside `embedding vector(768)` with an HNSW cosine index.
6. **Idempotent Deterministic Seed:** `supabase/seed.sql` uses `ON CONFLICT` upserts with deterministic IDs for Tenant A (`tenant-a`) and Tenant B (`tenant-b`) and contains zero real secrets or real user funds.

---

## 3. Applying Locally

```powershell
# Example with psql when DATABASE_URL is configured:
psql $env:DATABASE_URL -v ON_ERROR_STOP=1 -f supabase/migrations/0001_m1_auth_tenants_chat.sql
psql $env:DATABASE_URL -v ON_ERROR_STOP=1 -f supabase/migrations/0002_m1_knowledge_rag_memory.sql
psql $env:DATABASE_URL -v ON_ERROR_STOP=1 -f supabase/migrations/0050_m2_catalog_orders_tasks_media.sql
psql $env:DATABASE_URL -v ON_ERROR_STOP=1 -f supabase/migrations/0099_m2_finance_readonly_stub_view.sql
psql $env:DATABASE_URL -v ON_ERROR_STOP=1 -f supabase/seed.sql
```

Or use the Python CLI helper:

```powershell
uv run python scripts/seed/seed_data.py
```
