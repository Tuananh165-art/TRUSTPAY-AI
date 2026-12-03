# Operations Runbook (`RUNBOOK.md`) — TRUSTPAY AI (M1 + M2)

**Date:** 2026-11-28 · **OS:** Windows (PowerShell 5.1+ / 7+) · **D-Drive Policy:** All virtualenvs and package caches reside on `D:\`.

---

## 1. Prerequisites & Environment Policy

- **Node.js `v22.14.0`** + **pnpm `10.11.0`** (via Corepack)
- **uv `0.9.17`** + managed **CPython `3.12.12`** (inside `services/ai/.venv`)
- **D-Drive Caches:**
  - `UV_CACHE_DIR=D:\antigravity\.cache\uv`
  - `PLAYWRIGHT_BROWSERS_PATH=D:\antigravity\.cache\ms-playwright`
- **Safe Default Config (`.env` copied from `.env.example`):**
  - `APP_ENV=development`
  - `PAYMENT_MODE=mock`
  - `ENABLE_LIVE_PAYMENTS=false`
  - `AI_PROVIDER_MODE=mock`
  - `STORAGE_BACKEND=memory`
  - `LANGSMITH_TRACING=false`

---

## 2. Standard CLI Commands (`scripts/trustpay.ps1`)

| Command | Purpose |
|---|---|
| `.\scripts\trustpay.ps1 setup` | Creates `.env` if missing, runs `uv sync --project services/ai`, `pnpm install`, and installs Playwright Chromium to `D:\antigravity\.cache\ms-playwright`. |
| `.\scripts\trustpay.ps1 seed` | Verifies `MemoryRepository` seed parity against `worked_example.json` (`scripts/seed/seed_data.py`) and ingests/verifies corpus isolation (`scripts/ingest/ingest_corpus.py`). |
| `.\scripts\trustpay.ps1 dev` | Starts Sales A2A (`:8002`), AI Core FastAPI (`:8001`), and Next.js Web (`:3000`), waiting for `/healthz` + `/login` readiness. |
| `.\scripts\trustpay.ps1 test` | Runs backend `pytest -v`, frontend `tsc --noEmit`, `vitest run --run`, and `next build`. |
| `.\scripts\trustpay.ps1 test-security` | Runs security/ACL/redaction/media/A2A tests and validates `.env` is untracked and M3 paths are untouched. |
| `.\scripts\trustpay.ps1 eval` | Runs offline 5-suite eval (`scripts/eval/run_eval.py`) producing `docs/testing/EVAL_REPORT.md`. |
| `.\scripts\trustpay.ps1 demo` | Runs seed verification + 2-process A2A smoke + starts local stack and prints demo URL/prompt. |
| `.\scripts\trustpay.ps1 down` | Stops tracked PIDs and clears ports `8002`, `8001`, and `3000`. |

---

## 3. Troubleshooting & Failure Modes

| Symptom | Cause | Resolution |
|---|---|---|
| `DEGRADED` badge on `/readyz` | `AI_PROVIDER_MODE=live` without keys, or Redis unreachable | Normal in offline/local mode; deterministic `MockLLMProvider` and in-memory `VersionedCache` stay operational (`T21`). |
| `503 UPSTREAM_UNAVAILABLE` in Next.js BFF | `services/ai` (`:8001`) not running | Run `.\scripts\trustpay.ps1 dev` or check `D:\antigravity\.cache\trustpay-runtime\logs\ai.err.log`. |
| Port `3000` / `8001` / `8002` already in use | Previous dev process left running | Run `.\scripts\trustpay.ps1 down`. |
| `409 STALE_VERSION` / `TERMS_CHANGED` on approval | Quote or proposal version updated after page load | Click **Tải lại snapshot** in `/review/[proposalId]` or create a new proposal from Workspace. |
| `410 MEDIA_EXPIRED` on `/media/{id}` | Media exceeded the 24h access TTL (`MEDIA_RETENTION_HOURS=24`) or was deleted | Re-upload audio/image. Physical object deletion retries after database/Storage recovery; see `docs/engineering/MEDIA_RETENTION_POLICY.md` for the outage limit. |
| `docker info` engine offline | Docker Desktop not started | Use default `STORAGE_BACKEND=memory` (zero-Docker mode with full seed & ACL parity). |
