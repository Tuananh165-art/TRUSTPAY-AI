# Third-Party Libraries & Attribution (`THIRD_PARTY.md`) — TRUSTPAY AI (M1 + M2)

**Date:** 2026-11-28

---

## 1. Python Backend Dependencies (`services/ai/pyproject.toml`)

| Package | License / Ecosystem | Purpose |
|---|---|---|
| `fastapi`, `uvicorn`, `starlette` | MIT / BSD-3-Clause | Async REST + SSE HTTP API server (`:8001`). |
| `pydantic`, `pydantic-settings` | MIT | Contract validation, strict VND bounds, and env config. |
| `langgraph`, `langchain-core`, `langgraph-checkpoint-postgres` | MIT | Bounded multi-agent DAG state graph, `interrupt()`/`Command(resume=...)`, checkpointing. |
| `a2a-sdk` (`1.3.1`) | Apache-2.0 | Official Agent-to-Agent protocol server & client (`:8002`). |
| `openai`, `google-genai`, `tavily-python`, `langsmith` | MIT / Apache-2.0 | Optional live DeepSeek, Gemini, Tavily public search, and redacted tracing adapters. |
| `httpx`, `redis`, `psycopg`, `python-multipart` | BSD / MIT / LGPL | Async HTTP client, Redis cache client, PostgreSQL driver, multipart uploads. |
| `pillow`, `pyyaml`, `jsonschema`, `pytest`, `pytest-asyncio`, `hypothesis` | HPND / MIT | Image EXIF sanitization, frontmatter parsing, JSON Schema Draft 2020-12 checks, property-based tests. |
| Optional `[media-ml]` (`faster-whisper`, `opencv-python-headless`, `paddleocr`) & `[rerank]` (`sentence-transformers`) | MIT / Apache-2.0 | Optional local CPU STT, QR/OCR, and cross-encoder reranking. |

---

## 2. Node.js / Web Dependencies (`apps/web/package.json`)

| Package | License | Purpose |
|---|---|---|
| `next` (`15.5.29`), `react`, `react-dom` | MIT | App Router UI + same-origin Node BFF (`/api/v1/[...path]`). |
| `@tanstack/react-query` | MIT | Client query caching with persona-switch/logout cache purge. |
| `tailwindcss`, `lucide-react` | MIT / ISC | Accessible light/dark design system and SVG iconography. |
| `typescript`, `vitest`, `@testing-library/react`, `@testing-library/jest-dom`, `jsdom`, `@playwright/test` | Apache-2.0 / MIT | Typechecking, unit tests, and real Chromium/mobile E2E verification. |

---

## 3. Brand & Payment Disclaimer

TRUSTPAY AI is an independent student/hackathon demonstration system. It is **not** affiliated with, endorsed by, or connected to MoMo, NAPAS, VietQR production rails, or any live bank/payment gateway. All VietQR payloads and payment flows in M1 + M2 run in `MOCK_GUARDIAN_FIXTURE` / `DEMO_VIETQR_PREVIEW` mode with `ENABLE_LIVE_PAYMENTS=false`.
