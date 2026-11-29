# TRUSTPAY AI — Secure Agentic Fintech Workspace (M1 + M2)

TRUSTPAY AI is an independent Vietnamese-first multi-agent fintech workspace demonstrating safe orchestration across **Shopping**, **Personal Finance**, **Personal Assistant**, **Merchant Sales (A2A)**, and **Payment Proposal Preparation**, strictly separated from **AgentPay Guardian (M3)** via a server-enforced contract seam.

> [!NOTE]
> **Mock & Safety Disclaimer:** Default local execution runs in `PAYMENT_MODE=mock`, `ENABLE_LIVE_PAYMENTS=false`, `AI_PROVIDER_MODE=mock`, `STORAGE_BACKEND=memory`, and `LANGSMITH_TRACING=false`. TRUSTPAY AI is an independent engineering demonstration — it has **no** affiliation with MoMo and executes **zero** live money transfers.

---

## Architecture Highlights

- **Web Workspace (`apps/web`, `:3000`):** Next.js 15 App Router + TypeScript + Tailwind CSS + TanStack Query with same-origin Node BFF (`/api/v1/[...path]`), SSE streaming timeline (`AgentTimeline`), contextual domain panels (`ShoppingCards`, `FinancePanel`, `PersonalPanel`, `SalesPanel`), Voice STT & OCR/VietQR modals (`OcrQrUploadModal`, `VoiceRecorderModal`), **Payment Review Trusted UI** (`/review/[proposalId]`), **Guardian Audit** (`/audit`), and **Privacy/Settings** (`/settings`).
- **AI Core & Domain Orchestrator (`services/ai`, `:8001`):** FastAPI + compiled LangGraph `StateGraph` (`MemorySaver`, `interrupt()`/`Command(resume=...)`), deterministic Vietnamese VND parser (`app/core/money.py`), `ToolRegistry` (forbids `PAYMENT_EXECUTE`, enforces per-agent=4 / global=12 budgets), Hybrid RAG (`pgvector`/cosine + dual Vietnamese `simple`/`unaccent` FTS + RRF + reranking + PII-firewalled Tavily fallback), consent-gated memory, media STT/OCR/EMVCo VietQR CRC-16, and `RuntimeEvaluator` (`<= 2` bounded repairs).
- **Remote Sales A2A Peer (`services/ai/app/sales_a2a_server.py`, `:8002`):** Separate OS process using official `a2a-sdk==1.3.1` (`/.well-known/agent-card.json` + JSON-RPC `/`), HMAC bearer verification (`A2A_SHARED_SECRET`), SSRF allowlist (`A2A_TRUSTED_PEERS`), and strict tenant ACL.
- **Guardian Port Seam (`GuardianClient`):** `MockGuardianClient` (`MOCK_GUARDIAN_FIXTURE`) enforces `provider_call_count == 0` prior to human approval, on `DENY` (over-cap / over-budget / empty ledger / expired), on `409 STALE_VERSION` / `TERMS_CHANGED`, and on `POST /authorizations/{id}/revoke`.

---

## Quick Start (Windows / D-Drive Policy)

```powershell
cd d:\1.Cong_Viec\thi\TRUSTPAY-AI

# 1. Sync Python venv (services/ai/.venv), Node pnpm deps, and Playwright Chromium on D:\
.\scripts\trustpay.ps1 setup

# 2. Verify seed parity (worked_example.json) & corpus isolation
.\scripts\trustpay.ps1 seed

# 3. Start Sales A2A (:8002), AI Core (:8001), and Web Shell (:3000)
.\scripts\trustpay.ps1 dev

# Open http://127.0.0.1:3000/login and select "Minh Anh · Cá nhân (Tenant A)"
# Stop all local servers cleanly when done:
.\scripts\trustpay.ps1 down
```

### Verification & Eval Commands

```powershell
.\scripts\trustpay.ps1 test           # Backend pytest + Web tsc + Vitest + Next build
.\scripts\trustpay.ps1 test-security  # Security/ACL/A2A/Media tests (49 passed) + M3 boundary & .env check
.\scripts\trustpay.ps1 eval           # 5-suite offline eval (Routing 70/70, RAG MRR 1.0000, Security 15/15)
.\scripts\trustpay.ps1 demo           # Seed + 2-process A2A smoke + local stack startup
```

To run the real browser Playwright E2E suite:

```powershell
$env:PLAYWRIGHT_BROWSERS_PATH="D:\antigravity\.cache\ms-playwright"
.\scripts\trustpay.ps1 dev
pnpm --filter @trustpay/web test:e2e
.\scripts\trustpay.ps1 down
```

---

## Key Documentation

| Document | Purpose |
|---|---|
| [STATUS.md](STATUS.md) · [CHANGELOG.md](CHANGELOG.md) | Verified ticket/test matrix (`PASS`/`BLOCKED`) and full change & bugfix log |
| [docs/api/API.md](docs/api/API.md) | REST, SSE, BFF, Guardian Proxy, and Sales A2A endpoint catalog |
| [docs/data/DATA_MODEL.md](docs/data/DATA_MODEL.md) | SQL migration ownership (`0001–0099`), RLS, hybrid FTS, and `worked_example` parity |
| [docs/engineering/RUNBOOK.md](docs/engineering/RUNBOOK.md) | Windows D-drive setup, CLI usage, and troubleshooting |
| [docs/demo/DEMO_SCRIPT.md](docs/demo/DEMO_SCRIPT.md) | 4-minute North-Star + Policy Deny + OCR/QR mismatch walkthrough |
| [docs/testing/TEST_REPORT.md](docs/testing/TEST_REPORT.md) | Detailed backend pytest, A2A smoke, eval, and concurrent HTTP load benchmarks |
| [docs/security/THREAT_MODEL.md](docs/security/THREAT_MODEL.md) · [PRIVACY.md](docs/security/PRIVACY.md) | STRIDE/AI threat controls (`T01–T30`), consent memory, and 24h retention |
