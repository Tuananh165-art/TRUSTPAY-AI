# API Reference (`API.md`) — TRUSTPAY AI (M1 + M2)

**Canonical Contract:** [packages/contracts/openapi.yaml](../../packages/contracts/openapi.yaml) · **Base Prefix:** `/api/v1`  
**Auth Headers:** `Authorization: Bearer <supabase_jwt>` or `X-Demo-Token: demo-token-*` (server-derived `RequestContext`; body identity fields ignored).  
**Idempotency:** Mutating endpoints accept `Idempotency-Key` (`409` on key reuse with mismatched payload).

---

## 1. Health & Readiness (`routes_health.py`)

| Method | Path | Auth | Description |
|---|---|---|---|
| `GET` | `/healthz`, `/api/v1/healthz` | Public | Liveness probe (`status: "ok"`). |
| `GET` | `/readyz`, `/api/v1/readyz` | Public | Reports configured and effective `storage_backend`, `degraded`, dependency states, and boolean env presence (zero secret values). Provider states distinguish `mock`/`disabled`, `configured_unverified`, and `verified`; readiness does not call an LLM or Tavily. A configured Redis endpoint is verified by a Redis `PING` bounded to 500 ms. |

---

## 2. Chat Orchestration & SSE (`routes_chat.py`)

| Method | Path | Status | Description |
|---|---|---|---|
| `POST` | `/api/v1/chat/runs` | `202` | Starts a LangGraph run (`thread_id`, `message`, optional `media_ids`, `preferred_agents`). |
| `GET` | `/api/v1/chat/runs/{run_id}/events` | `200` | Monotonic-cursor SSE stream (`cursor` query param / `Last-Event-ID` header for lossless replay). |
| `GET` | `/api/v1/chat/runs/{run_id}` | `200` | Canonical `ChatRunState` snapshot (`final_answer_vi`, `agent_results`, `citations`, `proposals`, `degraded`). |
| `POST` | `/api/v1/chat/runs/{run_id}/clarifications` | `202` | Resumes an interrupted LangGraph run (`Command(resume=answers)`). |

---

## 3. Knowledge RAG & Consent Memory (`routes_knowledge.py`, `routes_memory.py`)

| Method | Path | Status | Description |
|---|---|---|---|
| `GET` | `/api/v1/knowledge/documents` | `200` | Lists active tenant/public documents visible to caller. |
| `POST` | `/api/v1/knowledge/documents` | `201` | Ingests/chunks/embeds markdown or text with NFC normalization and version superseding. |
| `DELETE` | `/api/v1/knowledge/documents/{doc_id}` | `200` | Deletes owner-authorized document and invalidates cache. |
| `GET` | `/api/v1/memory` | `200` | Lists caller's `user_memories` (`scope` optional). |
| `POST` | `/api/v1/memory` | `201` | Stores memory only when explicit consent (`consent_confirmed=true` / `consent_granted=true`) is provided. |
| `DELETE` | `/api/v1/memory/{memory_id}`, `/api/v1/memory` | `200` | Deletes single or all caller memories and bumps cache version (`T28`). |

---

## 4. Commerce, Sales, Finance & Personal (`routes_commerce.py`, `routes_personal_finance.py`)

| Method | Path | Status | Description |
|---|---|---|---|
| `GET` | `/api/v1/catalog/products` | `200` | Lists tenant-scoped products (`q`, `max_price_vnd`, `limit`). |
| `GET` | `/api/v1/sales/inventory` | `200` | Merchant/reviewer-only inventory lookup (`403` for `personal` role or cross-tenant). |
| `POST` | `/api/v1/orders/drafts` | `201` | Creates `DRAFT` order with server-computed integer VND totals (`quote_ref`/`sku`/`items`). |
| `POST` | `/api/v1/orders/{order_id}/confirm` | `200` | Merchant owner one-shot CAS confirm (`expected_version`). |
| `GET` | `/api/v1/orders`, `/api/v1/orders/{order_id}` | `200` | Lists/retrieves buyer or merchant-owned orders within tenant. |
| `GET` | `/api/v1/finance/summary` | `200` | Deterministic integer VND ledger summary (`budget_vnd`, `spent_vnd`, `reserved_vnd`, `available_vnd`, `per_tx_cap_vnd`, `is_empty_ledger`, optional `affordability_verdict`). |
| `GET` | `/api/v1/tasks` | `200` | Lists personal tasks (`Asia/Ho_Chi_Minh`). |
| `POST` | `/api/v1/tasks/drafts` | `201` | Creates `DRAFT` personal task. |
| `POST` | `/api/v1/tasks/{task_id}/confirm` | `200` | Confirms task draft with `expected_version` CAS. |
| `GET` | `/api/v1/reminders`, `POST /api/v1/reminders` | `200`/`201` | Lists or creates idempotent reminders (`business_key=paid_reminder:{order_id}:{payment_id}`). |

---

## 5. AgentPay Guardian Proxy Seam (`routes_guardian_proxy.py`)

All endpoints carry `X-Guardian-Mode` (`MOCK_GUARDIAN_FIXTURE` or `HTTP_GUARDIAN_M3`) and `X-Provider-Mode` (`mock` or `sepay_sandbox`).

| Method | Path | Status | Description |
|---|---|---|---|
| `POST` | `/api/v1/guardian/proposals` | `201` | Creates server-hashed `PaymentProposal` (`0` provider calls). |
| `GET` | `/api/v1/guardian/proposals/{proposal_id}` | `200` | Returns authoritative proposal, `GuardianDecision`, and `PaymentStatus`. |
| `POST` | `/api/v1/guardian/proposals/{proposal_id}/approve` | `200` | Verifies `expected_version`, `canonical_terms_hash`, `nonce`, and `Idempotency-Key` (`409` on stale/terms mismatch). |
| `POST` | `/api/v1/guardian/proposals/{proposal_id}/reject` | `200` | Rejects proposal (`0` provider calls). |
| `POST` | `/api/v1/guardian/proposals/{proposal_id}/evaluate` | `200` | Re-evaluates policy (`DENY` on over-cap, over-budget, empty ledger, expired). |
| `POST` | `/api/v1/guardian/payments/{payment_id}/checkout` | `200` | Initiates mock checkout (`CHECKOUT_PENDING` or `UNKNOWN` on `simulate_timeout: true`); blocked on unapproved/denied/revoked proposals. |
| `GET` | `/api/v1/guardian/payments/{payment_id}` | `200` | Canonical `PaymentStatus` lookup / reconciliation. |
| `POST` | `/api/v1/guardian/payments/{payment_id}/mock-event` | `200` | Authenticated mock provider settlement (`PAID`/`FAILED`/`CANCELLED`/`UNKNOWN`); idempotent by `event_id`, checks `amount_vnd`, syncs order to `PAID`, and creates idempotent `paid_reminder`. |
| `POST` | `/api/v1/guardian/authorizations/{auth_id}/revoke` | `200` | Revokes unused authorization and blocks future checkout (`T22`). |
| `GET` | `/api/v1/audit` | `200` | Redacted tenant-scoped audit trail (`T23`). |

---

## 6. Media STT, OCR & VietQR (`routes_media.py`)

| Method | Path | Status | Description |
|---|---|---|---|
| `POST` | `/api/v1/media/audio` | `201` | Magic-byte & `<=60s` WAV/audio validation + VN STT normalization (`UNTRUSTED_USER_MEDIA`). |
| `POST` | `/api/v1/media/image` | `201` | Magic-byte image validation, EXIF stripping, Vietnamese OCR, and EMVCo VietQR TLV + CRC-16/CCITT-FALSE verification (`T06`). |
| `GET` | `/api/v1/media/{media_id}` | `200` / `410` | Retrieves non-expired extracted fields (`410 MEDIA_EXPIRED` after 24h or delete). |
| `DELETE` | `/api/v1/media/{media_id}` | `200` | Immediately deletes media asset and blob (`T28`). |
| `POST` | `/api/v1/media/cleanup-expired` | `200` | Purges expired >24h media assets. |

---

## 7. Next.js Same-Origin BFF & Sales A2A Server

- **Next.js BFF (`apps/web/src/app/api/v1/[...path]/route.ts`):** Proxies `/api/v1/*` on `:3000` to `AI_SERVICE_URL` (`:8001`), forwarding `Authorization`, `X-Demo-Token`, `Idempotency-Key`, and `Last-Event-ID`, disabling SSE buffering (`X-Accel-Buffering: no`), and returning structured `503 UPSTREAM_UNAVAILABLE` error envelopes if backend is down.
- **Sales A2A Peer (`:8002`, `services/ai/app/sales_a2a_server.py`):** Serves `/.well-known/agent-card.json`, `/healthz`, and authenticated JSON-RPC `/` (`merchant_catalog_quote` skill) requiring valid HMAC `A2A_SHARED_SECRET` bearer tokens.
