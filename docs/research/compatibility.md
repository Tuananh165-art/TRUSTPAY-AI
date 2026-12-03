# Compatibility & Toolchain Matrix (`compatibility.md`) — TRUSTPAY AI (M1 + M2)

**Date:** 2026-11-28 · **Host OS Verified:** Windows (`D:\1.Cong_Viec\thi\TRUSTPAY-AI`)

---

## 1. Verified Runtime & Package Versions

| Layer | Component | Verified Version / Pin | Notes |
|---|---|---|---|
| **Python Runtime** | `uv` + CPython | `uv 0.9.17`, `cpython-3.12.12` (`D:\antigravity\.local\uv-python\...`) | Strictly `>=3.11,<3.13`; venv at `services/ai/.venv`; `UV_CACHE_DIR=D:\antigravity\.cache\uv`. |
| **Web / Orchestrator API** | FastAPI + Uvicorn + Pydantic | `fastapi>=0.115.0`, `uvicorn>=0.32.0`, `pydantic>=2.9.0`, `pydantic-settings>=2.6.0` | Serves `/api/v1/*` on `:8001`. |
| **Multi-Agent Graph** | LangGraph + LangChain Core | `langgraph>=0.2.50`, `langchain-core>=0.3.20`, `langgraph-checkpoint-postgres>=2.0.0` | Compiled `StateGraph` with `MemorySaver` in mock/local mode (`interrupt()`/`Command(resume=...)`). |
| **Agent-to-Agent (A2A)** | Official `a2a-sdk` | `a2a-sdk==1.3.1` (`a2a-sdk[http-server]>=0.2.0`) | Runs standalone server on `:8002` (`/.well-known/agent-card.json` + JSON-RPC `/`). |
| **LLM & Search Clients** | OpenAI SDK, Google GenAI, Tavily, LangSmith | `openai>=1.55.0`, `google-genai>=1.0.0`, `tavily-python>=0.5.0`, `langsmith>=0.2.0` | Offline deterministic `MockLLMProvider` active when `AI_PROVIDER_MODE=mock`. |
| **Media & Validation** | Pillow, Hypothesis, JSON Schema, Pytest | `pillow>=11.0.0`, `hypothesis>=6.120.0`, `jsonschema>=4.23.0`, `pytest>=8.3.0` | Optional `[media-ml]` (`faster-whisper`, `opencv-python-headless`, `paddleocr`) & `[rerank]` (`sentence-transformers`) gracefully degrade to deterministic mock/lexical engines when absent. |
| **Node.js / pnpm** | Node + Corepack pnpm | `Node v22.14.0`, `pnpm 10.11.0` | Monorepo workspace (`apps/*`, `packages/*`). |
| **Web UI** | Next.js + React + Tailwind + TanStack Query | `next ^15.2.4` (built `15.5.29`), `react ^19.0.0`, `@tanstack/react-query ^5.66.0`, `tailwindcss ^3.4.17` | Node-runtime BFF proxy `/api/v1/[...path]` on `:3000`. |
| **Frontend Testing** | Vitest + Testing Library + Playwright | `vitest ^3.0.7` (`v3.2.7`), `@testing-library/react ^16.2.0`, `@playwright/test ^1.50.1` | Playwright Chromium (`v1255`) installed to `D:\antigravity\.cache\ms-playwright`. |

---

## 2. Environment Modes & Degradation Compatibility

| Mode Flag | Local Default (Verified) | Hosted / Integration Target | Fallback Behavior When Dependency Absent |
|---|---|---|---|
| `APP_ENV` | `development` | `development` / `staging` | Safe local startup assertions (`ENABLE_LIVE_PAYMENTS=false`). |
| `PAYMENT_MODE` | `mock` | `mock` or `sepay_sandbox` (`M3`) | `MockGuardianClient` (`MOCK_GUARDIAN_FIXTURE`) enforces all VND, cap, stale, revoke, and `UNKNOWN` invariants locally. |
| `AI_PROVIDER_MODE` | `mock` | `live` (DeepSeek + Gemini) | Missing `DEEPSEEK_API_KEY` / `GEMINI_API_KEY` in `live` mode triggers `DEGRADED` deterministic fallback without crashing. |
| `STORAGE_BACKEND` | `memory` | `postgres` (Supabase pgvector) | `MemoryRepository` mirrors SQL RLS, dual Vietnamese FTS, 24h media TTL, and `worked_example.json` parity without Docker/Postgres. |
| `REDIS_URL` | `redis://127.0.0.1:6379/0` | Redis 7+ | `VersionedCache` falls back transparently to process-local bounded TTL cache (`T21`) when Redis is unreachable. |
| **Docker / Go / ffmpeg** | Offline / Not on PATH | Docker Compose / M3 Go `:8080` / `ffmpeg` | Zero-Docker native Python + Node workflow verified end-to-end on Windows; `[media-ml]` optional. |


## 3. LLM Model Selection and Evidence (2026-12-01)

| Provider function | Configured model | Current evidence | Live model confirmation |
|---|---|---|---|
| DeepSeek generation | `deepseek-chat` | Fake SDK round-trip verifies tool args, non-thinking request flag, and reasoning redaction (`test_llm_adapters.py`). | **UNVERIFIED**; provider smoke is opt-in and no key/request was used. |
| Gemini route / judge | `gemini-2.5-flash` | Fake SDK structured route and judge responses pass schema validation (`test_core_and_llm.py`). | **UNVERIFIED**; configured name does not prove account availability or returned model. |
| Gemini embeddings | `gemini-embedding-001`, `EMBEDDING_DIM=768` | Fake SDK batch test checks three inputs produce three normalized 768-dimensional vectors (`test_core_and_llm.py`). | **UNVERIFIED**; no real embedding request or corpus re-index was performed. Embedding 2 is not selected. |
| Tavily / LangSmith | API key only; no model | CLI connectivity probes are explicitly opt-in and outputs contain status only. | **UNVERIFIED**; no key or network probe was used. |

These are configuration and fake-SDK compatibility checks. They do not establish provider quota, account access, or live model identity.
