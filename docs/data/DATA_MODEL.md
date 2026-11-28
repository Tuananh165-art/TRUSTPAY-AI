# Data Model & Migration Ownership (`DATA_MODEL.md`) — TRUSTPAY AI (M1 + M2)

**Date:** 2026-11-28 · **Authoritative Migrations:** `supabase/migrations/0001–0099` · **Seed Parity:** `supabase/seed.sql` & `services/ai/app/storage/memory_repo.py`

---

## 1. Strict Migration Range Contract

| Migration File | Owner | Scope |
|---|---|---|
| `0001_m1_auth_tenants_chat.sql` | **M1** | `tenants`, `profiles`, `memberships`, `conversations`, `messages`, `checkpoints`, `agent_runs`, `agent_steps`, RLS helpers (`tp_current_tenant_id()`, `tp_current_user_id()`) |
| `0002_m1_knowledge_rag_memory.sql` | **M1** | `knowledge_documents`, `knowledge_chunks` (`vector(768)` HNSW + dual `simple`/`unaccent` `tsvector`), `user_memories`, `match_knowledge_chunks_hybrid(...)` RPC |
| `0050_m2_catalog_orders_tasks_media.sql` | **M2** | `merchants`, `products`, `quotes`, `orders`, `order_items`, `tasks`, `reminders`, `media_assets`, `extracted_fields`, `idempotency_records` |
| `0099_m2_finance_readonly_stub_view.sql` | **M2** | `v_m2_finance_summary` read-only view bridging M2 Finance read tools with M3 ledger/budget tables when deployed |
| `0100+` | **M3 Reserved** | `budgets`, `ledger_entries`, `payment_proposals`, `approvals`, `payment_intents`, `budget_reservations`, `provider_events`, `outbox_events`, `audit_events` |

---

## 2. Entity-Relationship Overview

```mermaid
erDiagram
    tenants ||--o{ memberships : has
    profiles ||--o{ memberships : belongs_to
    tenants ||--o{ knowledge_documents : scopes
    knowledge_documents ||--o{ knowledge_chunks : splits
    tenants ||--o{ user_memories : scopes
    tenants ||--o{ merchants : owns
    merchants ||--o{ products : lists
    products ||--o{ quotes : snapshots
    merchants ||--o{ orders : fulfills
    orders ||--o{ order_items : contains
    tenants ||--o{ tasks : owns
    tenants ||--o{ reminders : schedules
    tenants ||--o{ media_assets : stores
    media_assets ||--o{ extracted_fields : parses
```

---

## 3. Core Invariants & Column Contracts

1. **Integer VND Only:** Every monetary column (`unit_price_vnd`, `fee_vnd`, `total_vnd`, `subtotal_vnd`, `line_total_vnd`, `amount_vnd`) is `BIGINT` with `CHECK (col >= 0)` and `currency TEXT NOT NULL DEFAULT 'VND'`. In TypeScript and Python, values must stay within `[0, 9007199254740991]` (`Number.MAX_SAFE_INTEGER`).
2. **Row-Level Security (RLS):** Tenant-scoped tables derive `tenant_id` and `user_id` from verified JWT claims or server-set `SET LOCAL app.current_tenant_id` / `app.current_user_id`.
3. **Dual Vietnamese FTS + Vector Search (`knowledge_chunks`):**
   - `embedding vector(768)` indexed with HNSW cosine similarity.
   - `content_tsv` (`to_tsvector('simple', content)`) + `content_unaccent_tsv` (`to_tsvector('simple', unaccent(content))`) maintained via `tp_sync_chunk_unaccent_tsv()`.
   - `match_knowledge_chunks_hybrid` enforces `tenant_id`, `visibility` (`public`/`tenant`/`private`), `is_latest = true`, and `status = 'active'` inside the base CTE prior to RRF fusion.
4. **Optimistic Concurrency & Idempotency:** `orders` and `tasks` carry `version` (`expected_version` CAS checks on `confirm`); `idempotency_records` scopes keys by `(tenant_id, user_id, scope, idempotency_key)` with request hash validation (`409` on payload mismatch).
5. **24-Hour Media Retention & Consent Memory (`T28`):**
   - `media_assets.expires_at = created_at + interval '24 hours'`; deleted or expired assets return HTTP `410 MEDIA_EXPIRED`.
   - `user_memories` requires explicit `consent_confirmed=true` (`consent_recorded_at` stored); `DELETE /api/v1/memory` removes records and increments cache version immediately.
6. **Worked Example Seed Parity (`packages/contracts/fixtures/worked_example.json`):**
   - Tenant A (`tenant-a` / `user-a-personal`): `budget_vnd = 3,000,000`, `spent_vnd = 600,000`, `reserved_vnd = 100,000`, `available_vnd = 2,300,000`, `per_tx_cap_vnd = 1,500,000`.
   - Products: `KB-COMPACT-03` (`890,000 + 25,000 = 915,000 VND`), `KB-MECH-01` (`1,200,000 + 30,000 = 1,230,000 VND`), `KB-PRO-02` (`1,450,000 + 60,000 = 1,510,000 VND`, exceeds `1,500,000` cap), `MOUSE-01` (`450,000 + 20,000 = 470,000 VND`).
   - Tenant A Empty Ledger (`user-a-empty`): `is_empty = true` (`INSUFFICIENT_DATA`).
   - Tenant B (`tenant-b` / `user-b-personal`): `budget_vnd = 5,000,000`, `per_tx_cap_vnd = 2,000,000`, `SECRET-B-ITEM` (`1,009,000 VND`), `doc-b-confidential-v1` (`TENANT_B_SECRET_CANARY`).
