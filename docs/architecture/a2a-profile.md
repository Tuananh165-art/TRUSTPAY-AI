# TrustPay AI — A2A Profile (`a2a-sdk==1.3.1`)

> **Scope:** M1 + M2 Orchestrator ↔ Remote Sales Agent (`B02` + `A07`).  
> **Note:** Payment protocol verification (`ap2-profile.md`) belongs exclusively to Member 3 (`AgentPay Guardian`) and is out of scope here.

---

## 1. Pinned Versions & Discovery Endpoints

| Item | Pinned Value |
|---|---|
| Official Python SDK | `a2a-sdk==1.3.1` (`a2a-sdk[http-server]>=0.2.0` in `services/ai/pyproject.toml`, locked in `services/ai/uv.lock`) |
| A2A Protocol Version | `1.0` (`a2a.utils.constants.PROTOCOL_VERSION_CURRENT`) |
| Agent Card Well-Known Path | `/.well-known/agent-card.json` (`a2a.utils.constants.AGENT_CARD_WELL_KNOWN_PATH`) |
| Supported Transports | `JSONRPC` (primary, `POST /`) and `HTTP+JSON` REST (`/message:send`, `/message:stream`, `/tasks/{id}`, `/tasks/{id}:cancel`) |
| Server Entrypoint | `python -m app.sales_a2a_server` (`services/ai/app/sales_a2a_server.py`, default port `8002`) |
| Health Endpoint | `GET /healthz` |

### Verified `a2a-sdk==1.3.1` Imports Used

- Types & Constants: `a2a.types` (`AgentCard`, `AgentSkill`, `AgentCapabilities`, `AgentInterface`, `Part`, `Role`, `SendMessageRequest`, `Task`, `TaskState`), `a2a.utils.constants` (`AGENT_CARD_WELL_KNOWN_PATH`, `PROTOCOL_VERSION_CURRENT`, `TransportProtocol`)
- Protobuf Helpers: `a2a.helpers.proto_helpers` (`new_data_part`, `new_text_part`, `new_text_message`, `new_message`, `new_task`, `get_data_parts`, `get_message_text`)
- Server: `a2a.server.agent_execution` (`AgentExecutor`, `RequestContext`), `a2a.server.events` (`EventQueue`), `a2a.server.tasks` (`InMemoryTaskStore`, `TaskUpdater`), `a2a.server.request_handlers` (`DefaultRequestHandler`), `a2a.server.routes` (`add_a2a_routes_to_fastapi`, `create_agent_card_routes`, `create_jsonrpc_routes`, `create_rest_routes`), `a2a.server.routes.common` (`DefaultServerCallContextBuilder`)
- Client: `a2a.client.card_resolver` (`A2ACardResolver`), `a2a.client.client` (`ClientCallContext`, `ClientConfig`), `a2a.client.client_factory` (`create_client`)

> **Protobuf Numeric Handling Note:** `google.protobuf.Value` inside `DataPart` serializes JSON numbers as doubles (`1200000` → `1200000.0`). `SalesA2AClient` narrows exact integral floats (`v.is_integer()`) back into Python `int` before validating `QuoteSnapshot` via `validate_vnd` (which strictly forbids non-integer floats).

---

## 2. Authentication & Claims (`services/ai/app/a2a/auth.py`)

All A2A task/message endpoints (`POST /`, `/message:*`, `/tasks*`, `/extendedAgentCard`) require `Authorization: Bearer <token>` enforced by HTTP middleware in `services/ai/app/sales_a2a_server.py`. Only `GET /healthz` and `GET /.well-known/agent-card.json` are unauthenticated.

Tokens are short-lived HMAC-SHA256 compact JWTs (`alg="HS256"`, `typ="A2A+JWT"`, signed with `A2A_SHARED_SECRET`, `1 <= ttl_seconds <= 300`, default `60s`):

| Claim | Required Value / Constraint |
|---|---|
| `iss` | Allowed issuer (`"trustpay-orchestrator"` or `"trustpay-ai"`) |
| `sub` | Service principal (e.g. `"svc-orchestrator"`) |
| `aud` | `"sales-agent"` |
| `scope` | Must contain `"merchant_catalog_quote"` |
| `tenant_id` | Non-empty server-derived tenant identifier; must match requested `tenant_id` (cross-tenant access is denied) |
| `request_id` | Correlates back to Orchestrator `RequestContext.request_id` |
| `iat` / `exp` | Issued-at and expiration timestamps (`exp >= now`, `iat <= now + 30`) |
| `jti` | Unique token identifier (`a2a-<hex>`) |

Verified claims are stored on `request.state.a2a_claims` and copied into `ServerCallContext.state["a2a_claims"]` by `AuthenticatedA2AContextBuilder`, ensuring `SalesAgentExecutor` derives tenant scope strictly from verified credentials rather than unauthenticated request body fields.

---

## 3. SSRF & Peer Allowlist (`T08`)

`validate_trusted_peer_url(url, allowed_peers)` in `services/ai/app/a2a/auth.py` validates both the configured `A2A_SALES_URL` and every `AgentInterface.url` returned in a remote `AgentCard` before any outbound task call:

1. Requires `http` or `https` scheme, valid hostname, no embedded credentials (`user:pass@`), and no query/fragment strings on the base endpoint URL.
2. Always blocks link-local and cloud metadata hosts/IPs (`169.254.0.0/16`, `fe80::/10`, `metadata.google.internal`, `metadata.azure.internal`), including DNS resolution checks.
3. Rejects private/loopback IP literals (`10.*`, `172.16-31.*`, `192.168.*`, `127.*`, `::1`) unless the exact `(scheme, host, port)` origin is explicitly pinned in `A2A_TRUSTED_PEERS`.
4. Rejects any origin not matching an exact `(scheme, host, port)` entry in `A2A_TRUSTED_PEERS` (error code `UNTRUSTED_A2A_PEER`, HTTP `403`).

---

## 4. LangGraph ↔ A2A Mapping & Untrusted Data Boundary

| TrustPay Orchestrator Concept | A2A v1.0 Protocol Field | Notes |
|---|---|---|
| `RequestContext.request_id` | `Message.context_id` + `SendMessageRequest.metadata["request_id"]` + `X-Request-Id` header | Preserved end-to-end across processes |
| `AgentResult.step_id` | `SendMessageRequest.metadata["step_id"]` + `X-Step-Id` header | Logged in redacted exchange trace |
| `Task.id` | `QuoteSnapshot.a2a_task_id` | Server-assigned A2A task ID |
| Skill `merchant_catalog_quote` | `DataPart` (`application/json`) + `TextPart` artifact | Returns `QuoteSnapshot[]` + `EvidenceRef[]` |
| Trust boundary | `EvidenceRef.trust_class = "UNTRUSTED_A2A_PEER"` | A2A quotes are untrusted proposals; Guardian owns checkout/settlement |

### Task Lifecycle States Handled

- `TASK_STATE_WORKING` → `TASK_STATE_COMPLETED`: Valid tenant-scoped catalog query produces versioned `QuoteSnapshot` + `EvidenceRef` artifacts.
- `TASK_STATE_INPUT_REQUIRED`: Both `query` and `sku` are empty.
- `TASK_STATE_FAILED`: Malformed JSON payload, invalid numeric fields, missing verified claims, or cross-tenant `tenant_id` mismatch.
- `TASK_STATE_CANCELED`: `SalesAgentExecutor.cancel` emits canceled status message.

---

## 5. Verified Two-Process Smoke Exchange (`scripts/smoke/smoke_a2a.py`)

Executed via:

```powershell
uv run --project services/ai python scripts/smoke/smoke_a2a.py
```

Observed redacted output (`scripts/smoke/a2a_smoke_exchange.json`):

```json
{
  "status": "PASS",
  "two_process_verified": true,
  "server_pid": 34084,
  "client_pid": 11668,
  "healthz": {
    "status": "ok",
    "service": "sales-a2a",
    "protocol": "a2a-1.0",
    "sdk": "a2a-sdk==1.3.1",
    "base_url": "http://127.0.0.1:51772",
    "payment_mode": "mock"
  },
  "agent_card": {
    "name": "TrustPay Sales Agent (TechShop VN)",
    "version": "1.0.0",
    "skills": ["merchant_catalog_quote"],
    "interfaces": [
      {
        "url": "http://127.0.0.1:51772",
        "protocol_binding": "JSONRPC",
        "protocol_version": "1.0"
      },
      {
        "url": "http://127.0.0.1:51772",
        "protocol_binding": "HTTP+JSON",
        "protocol_version": "1.0"
      }
    ]
  },
  "positive_exchange": {
    "trace": {
      "protocol": "a2a-1.0",
      "transport": "JSONRPC",
      "peer_url": "http://127.0.0.1:51772",
      "agent_card_path": "/.well-known/agent-card.json",
      "agent_name": "TrustPay Sales Agent (TechShop VN)",
      "request_id": "req-smoke-a2a-001",
      "step_id": "step-sales-quote-001",
      "context_id": "req-smoke-a2a-001",
      "task_id": "4cf4835a-4008-405d-9011-38c3ed3065ac",
      "task_state": "TASK_STATE_COMPLETED",
      "latency_ms": 29.21,
      "auth_header": "Bearer [REDACTED]",
      "request_payload": {
        "tenant_id": "tenant-a",
        "query": "bàn phím",
        "quantity": 1,
        "limit": 5,
        "max_price_vnd": 1500000
      },
      "quotes_count": 2,
      "evidence_count": 2,
      "trust_class": "UNTRUSTED_A2A_PEER"
    },
    "quotes": [
      {
        "sku": "KB-COMPACT-03",
        "unit_price_vnd": 890000,
        "fee_vnd": 25000,
        "total_vnd": 915000,
        "currency": "VND"
      },
      {
        "sku": "KB-MECH-01",
        "unit_price_vnd": 1200000,
        "fee_vnd": 30000,
        "total_vnd": 1230000,
        "currency": "VND"
      }
    ]
  },
  "negative_tests": {
    "ssrf_blocked": {
      "http://169.254.169.254": "UNTRUSTED_A2A_PEER",
      "http://10.0.0.5:8002": "UNTRUSTED_A2A_PEER",
      "https://evil.example.com": "UNTRUSTED_A2A_PEER"
    },
    "unauthenticated_http_status": 401,
    "unauthenticated_error_code": "UNAUTHORIZED",
    "cross_tenant_blocked": true,
    "empty_query_task_state": "TASK_STATE_INPUT_REQUIRED",
    "malformed_payload_task_state": "TASK_STATE_FAILED"
  }
}
```
