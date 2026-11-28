# TrustPay AI (M1 + M2) — Privacy, Consent & Data Retention

**Scope:** M1 + M2 user data handling (`user_memories`, ephemeral audio/image uploads, LangSmith/local trace redaction, and immediate deletion).

---

## 1. Consent-Gated Long-Term Memory (`user_memories`)

- **Default Off:** No user preference or profile fact is persisted to long-term memory unless `consent_confirmed=true` (or `consent_granted=true`) is explicitly submitted to `POST /api/v1/memory` (enforced in `app/memory/service.py`, raising `CONSENT_REQUIRED` otherwise).
- **Strict Scoping:** Every `UserMemoryRecord` is bound to `(ctx.tenant_id, ctx.user_id)` derived from server-verified auth headers, never from client request bodies.
- **Provenance & Expiration:** Records capture `consent_recorded_at`, `provenance`, and optional `expires_at` (`ttl_days`).
- **Immediate Deletion (`T28`):** `DELETE /api/v1/memory` (single `id` or full purge) deletes/soft-deletes records immediately and invalidates `memory:{user_id}` and `user:{user_id}` scopes plus bumps `corpus_v` in `VersionedCache`, preventing any subsequent stale memory cache hit.

---

## 2. Ephemeral Media Retention (24h Lifecycle, `T06` & `T28`)

- **Explicit Capture/Upload Only:** Voice audio (`POST /api/v1/media/audio`) and receipt/QR images (`POST /api/v1/media/image`) are processed only upon explicit user upload with `consent_recorded=true`.
- **Metadata Stripping:** Uploaded JPEG/PNG/WEBP images are re-encoded via Pillow into clean pixel buffers (`validate_and_sanitize_image_upload` in `app/media/validators.py`), stripping EXIF camera identifiers, GPS coordinates, ICC profiles, and comments before persistence.
- **Hard 24h TTL & Deletion:** `compute_media_expires_at` caps `expires_at` at `<= 24` hours (`MEDIA_RETENTION_HOURS=24`).
  - Accessing an expired asset via `GET /api/v1/media/{media_id}` returns `410 Gone` (`ExpiredMediaError`).
  - `DELETE /api/v1/media/{media_id}` immediately removes the database/repository record, extracted fields, and local sanitized file.
  - `POST /api/v1/media/cleanup-expired` purges all expired media assets and files older than 24h.

---

## 3. Trace, Log & Outbound Search Privacy (`T23`)

- **Trace & Log Redaction:** `redact_value`, `redact_string` (`app/core/redaction.py`), and `build_redacted_trace_payload` (`app/evaluation/langsmith_eval.py`) strip:
  - API keys and tokens (`sk-*`, `AIza*`, `tvly-*`, `lsv2_*`, `Bearer *`, `eyJ*` JWTs)
  - Sensitive keys (`api_key`, `authorization`, `x-demo-token`, `password`, `secret`, `reasoning_content`)
  - Raw media blobs (`audio_base64`, `image_base64`, `data:audio/*;base64,*`, `data:image/*;base64,*`)
  - Vietnamese/standard PII patterns (emails, `+84`/`0...` phone numbers, 13–19 digit card numbers)
- **Tavily Public Web Firewall:** `check_tavily_query_safety` (`app/rag/tavily_tool.py`) blocks any outbound public web query containing emails, phones, card/account numbers, secret tokens, or private tenant/internal keywords (`tenant-b`, `password`, `cccd`, `nội bộ`, etc.) before any external HTTP call occurs.
- **No Financial/Auth Caching (`T21`):** `VersionedCache` rejects caching of `finance`, `budget`, `ledger`, `payment`, `approval`, `guardian`, `auth`, and `session` namespaces.
