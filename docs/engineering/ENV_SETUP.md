# Environment setup

Copy `.env.example` to `.env` only when a local environment file does not already exist. The example contains safe mock defaults and blank provider credentials; do not replace or inspect an existing `.env` automatically.

The runtime reads the names declared by `services/ai/app/core/config.py`. Process environment variables take precedence over values in `.env`. The supported AI modes are `mock` and `real`; `hosted` is not a valid mode. M1/M2 must keep `ENABLE_LIVE_PAYMENTS=false`; live payments are rejected at startup.

Keep `AI_PROVIDER_MODE=mock`, `PAYMENT_MODE=mock`, `STORAGE_BACKEND=memory`, and `LANGSMITH_TRACING=false` for offline development and tests. Blank provider keys mean no provider authentication is available. Never put real credentials in `.env.example`, source control, test output, or traces.

Only variables consumed by the current `Settings` model are active in `.env.example`. Provider, cache, or payment variables that are not wired into the M1/M2 runtime are omitted; AP2 and SePay configuration belongs to the M3 owner.

Compose keeps AI in `mock` mode unless `COMPOSE_AI_PROVIDER_MODE=real` is set in the private root `.env`. Jev receives the bounded, redacted latest message only in real mode with `ENABLE_TYPESAFE_CHAT_ROUTING=true`. The template defaults remain mock/off.

### Tavily and SePay Sandbox in Compose

- Tavily requires `COMPOSE_AI_PROVIDER_MODE=real`, `ENABLE_TAVILY_SEARCH=true` and a Tavily key in the private root `.env`. Run `docker compose up --build -d`. Try “Tra cứu web công khai về cách khóa thẻ ngân hàng khi bị mất ở Việt Nam và trích nguồn.” The FAQ pipeline calls Tavily when internal evidence is insufficient and the query passes the public-data check. A fresh external citation is evidence for the run. A cache hit can reuse a previous source. An unavailable provider returns no new web evidence.
- Payment defaults to `PAYMENT_MODE=mock`. To use SePay Sandbox, first start the M3 Guardian service with its own SePay Sandbox configuration. Set `PAYMENT_MODE=sandbox` and `GUARDIAN_INTERNAL_URL` in the root `.env` to the reachable Guardian base URL. Use `http://host.docker.internal:8080` for a service exposed on the Docker Desktop host. Guardian authenticates the existing AI-to-Guardian service credential. Run `docker compose up --build -d`, create a proposal and use Payment Review to authorize and request checkout. Guardian owns the actual checkout and callback. Confirm settlement using Guardian's canonical payment state. The M1/M2 Compose file has no M3 service build and the PaymentStatus contract does not expose a hosted checkout link.
- `configured_unverified` in readiness reports configuration. Compose parsing, the keys being present and a payment mode badge do not establish that Tavily, Guardian or SePay has responded successfully.

### Chat memory, cache and sessions

Compose uses a memory repository and LangGraph checkpoints for chat execution. Runs sharing a conversation thread store separate checkpoints. Restarting AI clears local memory records and checkpoints. Redis or the configured Upstash cache stores retrieval results, subject to scope and version. Budget, ledger, approval, payment status and authentication use their authoritative services.

In **Cài đặt & Quyền riêng tư**, consent to save a preference named `preferred_sku` with value `KB-MECH-01`. Ask for keyboard quotes. When the SKU appears in the results, Shopping adds a saved-preference note. The note does not change quote ordering or payment selection. Deleting the memory removes the note from the next run. Other memory keys remain accessible through Settings.

Demo authentication is stored in the browser tab. Hosted login uses server session cookies. Chat messages currently visible in the page are UI state. A page reload can clear the visible transcript even if the login is restored.
