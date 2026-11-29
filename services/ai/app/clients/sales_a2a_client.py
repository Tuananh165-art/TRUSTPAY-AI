"""Official `a2a-sdk` client for discovering and querying the remote Sales Agent (A07 + T08)."""

from __future__ import annotations

import time
import uuid
from datetime import datetime, timezone
from typing import Any, Sequence

import httpx
from a2a.client.card_resolver import A2ACardResolver
from a2a.client.client import ClientCallContext, ClientConfig
from a2a.client.client_factory import create_client
from a2a.helpers.proto_helpers import (
    get_data_parts,
    get_message_text,
    new_data_part,
    new_message,
)
from a2a.types import AgentCard, Part, Role, SendMessageRequest, Task, TaskState
from a2a.utils.constants import AGENT_CARD_WELL_KNOWN_PATH, TransportProtocol
from pydantic import BaseModel, ConfigDict, Field

from app.a2a.auth import (
    UntrustedPeerError,
    mint_a2a_service_token,
    validate_trusted_peer_url,
)
from app.core.config import Settings, get_settings
from app.core.contracts import EvidenceRef, QuoteSnapshot
from app.core.errors import AppError, ProviderError
from app.core.redaction import redact_value

_INT_QUOTE_FIELDS = (
    "quote_version",
    "quantity",
    "unit_price_vnd",
    "fee_vnd",
    "total_vnd",
    "stock_available",
)


class SalesA2AExchangeResult(BaseModel):
    """Typed, redacted result from a remote Sales Agent A2A quote invocation."""

    model_config = ConfigDict(extra="forbid")

    request_id: str
    step_id: str
    context_id: str
    task_id: str | None = None
    peer_url: str
    agent_name: str
    task_state: str
    summary_text: str = ""
    quotes: list[QuoteSnapshot] = Field(default_factory=list)
    evidence: list[EvidenceRef] = Field(default_factory=list)
    trace: dict[str, Any] = Field(default_factory=dict)


def _narrow_protobuf_quote_ints(raw: dict[str, Any]) -> dict[str, Any]:
    """Convert integral floats from google.protobuf.Value back to exact Python ints."""
    normalized = dict(raw)
    for field_name in _INT_QUOTE_FIELDS:
        val = normalized.get(field_name)
        if isinstance(val, float) and val.is_integer():
            normalized[field_name] = int(val)
    return normalized


def _normalize_agent_card_interfaces(
    card: AgentCard,
    allowed_peers: Sequence[str],
) -> None:
    """Validate every AgentCard supported_interface URL against A2A_TRUSTED_PEERS (T08)."""
    if not card.supported_interfaces:
        raise UntrustedPeerError("AgentCard declares no supported_interfaces")
    for iface in card.supported_interfaces:
        validate_trusted_peer_url(iface.url, allowed_peers=allowed_peers)


class SalesA2AClient:
    """Official `a2a-sdk` client wrapping card discovery, SSRF checks, auth, and quote parsing."""

    def __init__(
        self,
        *,
        base_url: str | None = None,
        allowed_peers: Sequence[str] | None = None,
        shared_secret: str | None = None,
        timeout_seconds: float = 8.0,
        settings: Settings | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._base_url = (base_url or self._settings.A2A_SALES_URL).strip()
        self._allowed_peers = (
            list(allowed_peers)
            if allowed_peers is not None
            else self._settings.trusted_peers_list
        )
        self._shared_secret = (
            shared_secret if shared_secret is not None else self._settings.A2A_SHARED_SECRET
        )
        self._timeout_seconds = timeout_seconds

    def _validate_peer(self, url: str) -> str:
        return validate_trusted_peer_url(url, allowed_peers=self._allowed_peers)

    async def discover_agent_card(
        self,
        *,
        peer_url: str | None = None,
        httpx_client: httpx.AsyncClient | None = None,
    ) -> AgentCard:
        """Validate peer URL allowlist and fetch AgentCard via official `A2ACardResolver`."""
        target = self._validate_peer(peer_url or self._base_url)

        async def _resolve(client: httpx.AsyncClient) -> AgentCard:
            resolver = A2ACardResolver(
                httpx_client=client,
                base_url=target,
                agent_card_path=AGENT_CARD_WELL_KNOWN_PATH,
            )
            card = await resolver.get_agent_card()
            _normalize_agent_card_interfaces(card, self._allowed_peers)
            return card

        if httpx_client is not None:
            return await _resolve(httpx_client)

        async with httpx.AsyncClient(timeout=self._timeout_seconds) as client:
            return await _resolve(client)

    async def request_catalog_quote(
        self,
        *,
        tenant_id: str,
        query: str = "",
        max_price_vnd: int | None = None,
        sku: str | None = None,
        quantity: int = 1,
        limit: int = 5,
        request_id: str | None = None,
        step_id: str | None = None,
        peer_url: str | None = None,
        override_token: str | None = None,
        httpx_client: httpx.AsyncClient | None = None,
    ) -> SalesA2AExchangeResult:
        """Discover card, send authenticated `merchant_catalog_quote`, and parse typed quotes."""
        started = time.perf_counter()
        rid = (request_id or "").strip() or f"req-{uuid.uuid4().hex[:12]}"
        sid = (step_id or "").strip() or f"step-{uuid.uuid4().hex[:10]}"
        validated_peer = self._validate_peer(peer_url or self._base_url)

        token = override_token or mint_a2a_service_token(
            tenant_id=tenant_id,
            request_id=rid,
            secret=self._shared_secret,
            ttl_seconds=60,
        )

        payload: dict[str, Any] = {
            "tenant_id": tenant_id,
            "query": query,
            "quantity": quantity,
            "limit": limit,
        }
        if max_price_vnd is not None:
            payload["max_price_vnd"] = max_price_vnd
        if sku is not None:
            payload["sku"] = sku

        async def _execute_with_client(http_client: httpx.AsyncClient) -> SalesA2AExchangeResult:
            card = await self.discover_agent_card(peer_url=validated_peer, httpx_client=http_client)
            client_cfg = ClientConfig(
                streaming=False,
                polling=False,
                httpx_client=http_client,
                supported_protocol_bindings=[TransportProtocol.JSONRPC.value],
                use_client_preference=True,
                accepted_output_modes=["application/json", "text/plain"],
            )
            a2a_client = await create_client(card, client_config=client_cfg)

            # Map LangGraph request_id -> A2A context_id and step_id -> message/task metadata
            outbound_msg = new_message(
                parts=[new_data_part(payload, media_type="application/json")],
                role=Role.ROLE_USER,
                context_id=rid,
                task_id=None,
            )
            send_req = SendMessageRequest(
                message=outbound_msg,
                metadata={
                    "request_id": rid,
                    "step_id": sid,
                    "skill_id": "merchant_catalog_quote",
                },
            )
            call_ctx = ClientCallContext(
                timeout=self._timeout_seconds,
                service_parameters={
                    "Authorization": f"Bearer {token}",
                    "X-Request-Id": rid,
                    "X-Step-Id": sid,
                },
            )

            final_task: Task | None = None
            text_chunks: list[str] = []
            raw_data_parts: list[Any] = []

            async for event in a2a_client.send_message(send_req, context=call_ctx):
                if event.HasField("task"):
                    final_task = event.task
                elif event.HasField("message"):
                    msg_text = get_message_text(event.message)
                    if msg_text:
                        text_chunks.append(msg_text)
                    raw_data_parts.extend(get_data_parts(event.message.parts))
                elif event.HasField("artifact_update"):
                    raw_data_parts.extend(get_data_parts(event.artifact_update.artifact.parts))
                elif event.HasField("status_update") and event.status_update.status.HasField(
                    "message"
                ):
                    msg_text = get_message_text(event.status_update.status.message)
                    if msg_text:
                        text_chunks.append(msg_text)

            task_id_out: str | None = None
            task_state_name = "TASK_STATE_UNSPECIFIED"
            if final_task is not None:
                task_id_out = final_task.id or None
                task_state_name = TaskState.Name(final_task.status.state)
                if final_task.status.HasField("message"):
                    status_text = get_message_text(final_task.status.message)
                    if status_text:
                        text_chunks.append(status_text)
                for art in final_task.artifacts:
                    raw_data_parts.extend(get_data_parts(art.parts))

                if final_task.status.state in (
                    TaskState.TASK_STATE_FAILED,
                    TaskState.TASK_STATE_REJECTED,
                    TaskState.TASK_STATE_CANCELED,
                ):
                    err_msg = text_chunks[-1] if text_chunks else f"A2A task failed ({task_state_name})"
                    raise ProviderError(
                        err_msg,
                        code="A2A_TASK_FAILED",
                        details={"task_id": task_id_out, "state": task_state_name},
                    )

            quotes: list[QuoteSnapshot] = []
            evidence: list[EvidenceRef] = []
            for part_obj in raw_data_parts:
                if not isinstance(part_obj, dict):
                    continue
                for q_raw in part_obj.get("quotes") or []:
                    if isinstance(q_raw, dict):
                        quotes.append(
                            QuoteSnapshot.model_validate(_narrow_protobuf_quote_ints(q_raw))
                        )
                for ev_raw in part_obj.get("evidence") or []:
                    if isinstance(ev_raw, dict):
                        ev = EvidenceRef.model_validate(ev_raw)
                        if ev.trust_class != "UNTRUSTED_A2A_PEER":
                            ev = ev.model_copy(update={"trust_class": "UNTRUSTED_A2A_PEER"})
                        evidence.append(ev)

            latency_ms = round((time.perf_counter() - started) * 1000, 2)
            trace_payload = redact_value(
                {
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "protocol": "a2a-1.0",
                    "transport": "JSONRPC",
                    "peer_url": validated_peer,
                    "agent_card_path": AGENT_CARD_WELL_KNOWN_PATH,
                    "agent_name": card.name,
                    "request_id": rid,
                    "step_id": sid,
                    "context_id": rid,
                    "task_id": task_id_out,
                    "task_state": task_state_name,
                    "latency_ms": latency_ms,
                    "auth_header": "Bearer [REDACTED]",
                    "request_payload": payload,
                    "quotes_count": len(quotes),
                    "evidence_count": len(evidence),
                    "trust_class": "UNTRUSTED_A2A_PEER",
                }
            )
            return SalesA2AExchangeResult(
                request_id=rid,
                step_id=sid,
                context_id=rid,
                task_id=task_id_out,
                peer_url=validated_peer,
                agent_name=card.name,
                task_state=task_state_name,
                summary_text="\n".join(dict.fromkeys(text_chunks)),
                quotes=quotes,
                evidence=evidence,
                trace=trace_payload,
            )

        try:
            if httpx_client is not None:
                return await _execute_with_client(httpx_client)
            async with httpx.AsyncClient(timeout=self._timeout_seconds) as client:
                return await _execute_with_client(client)
        except AppError:
            raise
        except httpx.TimeoutException as exc:
            raise ProviderError(
                "Sales A2A peer request timed out",
                code="A2A_TIMEOUT",
                details={"peer_url": validated_peer, "timeout_seconds": self._timeout_seconds},
            ) from exc
        except httpx.HTTPStatusError as exc:
            status = exc.response.status_code if exc.response is not None else 502
            raise ProviderError(
                f"Sales A2A peer returned HTTP {status}",
                code="A2A_HTTP_ERROR",
                status_code=status if status in (401, 403) else 503,
                details={"peer_url": validated_peer, "http_status": status},
            ) from exc
        except Exception as exc:
            raise ProviderError(
                f"Sales A2A peer invocation error: {type(exc).__name__}",
                code="A2A_PEER_ERROR",
                details={"peer_url": validated_peer, "detail": str(redact_value(str(exc)))},
            ) from exc
