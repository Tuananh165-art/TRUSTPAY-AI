"""Remote Sales Agent A2A Executor implementing `merchant_catalog_quote` (B02)."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any

from a2a.helpers.proto_helpers import (
    get_data_parts,
    get_message_text,
    new_data_part,
    new_task,
    new_text_message,
    new_text_part,
)
from a2a.server.agent_execution import AgentExecutor, RequestContext
from a2a.server.events import EventQueue
from a2a.server.tasks import TaskUpdater
from a2a.types import (
    AgentCapabilities,
    AgentCard,
    AgentInterface,
    AgentSkill,
    Role,
    TaskState,
)
from a2a.utils.constants import PROTOCOL_VERSION_CURRENT, TransportProtocol

from app.a2a.auth import A2AServiceClaims
from app.core.contracts import EvidenceRef, QuoteSnapshot
from app.core.money import validate_vnd
from app.storage.base import ForbiddenTenantError, RepositoryPort, ResourceNotFoundError
from app.storage.memory_repo import MemoryRepository

SALES_SKILL_ID = "merchant_catalog_quote"


def create_sales_agent_card(base_url: str) -> AgentCard:
    """Build the A2A v1.0 AgentCard for the remote TrustPay Sales Agent."""
    clean_base = base_url.rstrip("/")
    return AgentCard(
        name="TrustPay Sales Agent (TechShop VN)",
        description=(
            "Remote merchant catalog & versioned integer-VND quote server for TrustPay AI "
            "(skill: merchant_catalog_quote)."
        ),
        version="1.0.0",
        supported_interfaces=[
            AgentInterface(
                url=clean_base,
                protocol_binding=TransportProtocol.JSONRPC.value,
                protocol_version=PROTOCOL_VERSION_CURRENT,
            ),
            AgentInterface(
                url=clean_base,
                protocol_binding=TransportProtocol.HTTP_JSON.value,
                protocol_version=PROTOCOL_VERSION_CURRENT,
            ),
        ],
        capabilities=AgentCapabilities(
            streaming=True,
            push_notifications=False,
        ),
        default_input_modes=["application/json", "text/plain"],
        default_output_modes=["application/json", "text/plain"],
        skills=[
            AgentSkill(
                id=SALES_SKILL_ID,
                name="Merchant Catalog Quote",
                description=(
                    "Search tenant-scoped merchant catalog and issue versioned integer-VND "
                    "QuoteSnapshot + EvidenceRef records."
                ),
                tags=["catalog", "quote", "vnd", "ecommerce", "techshop"],
                examples=[
                    '{"tenant_id":"tenant-a","query":"bàn phím","max_price_vnd":1500000,"quantity":1}'
                ],
                input_modes=["application/json", "text/plain"],
                output_modes=["application/json", "text/plain"],
            )
        ],
    )


def _compute_quote_hash(
    *,
    quote_id: str,
    quote_version: int,
    tenant_id: str,
    merchant_ref: str,
    sku: str,
    quantity: int,
    unit_price_vnd: int,
    fee_vnd: int,
    total_vnd: int,
    expires_at: str,
) -> str:
    payload = {
        "quote_id": quote_id,
        "quote_version": quote_version,
        "tenant_id": tenant_id,
        "merchant_ref": merchant_ref,
        "sku": sku,
        "quantity": quantity,
        "unit_price_vnd": unit_price_vnd,
        "fee_vnd": fee_vnd,
        "total_vnd": total_vnd,
        "currency": "VND",
        "expires_at": expires_at,
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    digest = hashlib.sha256(encoded.encode("utf-8")).hexdigest()
    return f"sha256:{digest}"


def _coerce_optional_int(value: Any, *, field_name: str) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool):
        raise ValueError(f"{field_name} must be an integer, got bool")
    if isinstance(value, float):
        if value.is_integer():
            value = int(value)
        else:
            raise ValueError(f"{field_name} must be an integer VND, got non-integer float")
    return validate_vnd(value, field_name=field_name)


class SalesAgentExecutor(AgentExecutor):
    """A2A AgentExecutor handling `merchant_catalog_quote` with strict tenant isolation."""

    def __init__(self, repo: RepositoryPort | None = None) -> None:
        self._repo: RepositoryPort = repo or MemoryRepository()

    @property
    def repo(self) -> RepositoryPort:
        return self._repo

    def _extract_claims(self, context: RequestContext) -> A2AServiceClaims | None:
        if context.call_context is None:
            return None
        raw = context.call_context.state.get("a2a_claims")
        if isinstance(raw, A2AServiceClaims):
            return raw
        if isinstance(raw, dict):
            return A2AServiceClaims.model_validate(raw)
        return None

    def _parse_request_payload(self, context: RequestContext) -> dict[str, Any]:
        message = context.message
        if message is None:
            return {}

        data_parts = get_data_parts(message.parts)
        for item in data_parts:
            if isinstance(item, dict):
                return item
            raise ValueError("DataPart payload must be a JSON object")

        raw_text = (get_message_text(message) or "").strip()
        if not raw_text:
            return {}
        if raw_text.startswith("{") or raw_text.startswith("["):
            parsed = json.loads(raw_text)
            if not isinstance(parsed, dict):
                raise ValueError("JSON request payload must be an object")
            return parsed
        return {"query": raw_text}

    async def execute(
        self,
        context: RequestContext,
        event_queue: EventQueue,
    ) -> None:
        task_id = context.task_id or "task-unknown"
        context_id = context.context_id or "ctx-unknown"
        if context.current_task is None:
            initial_task = new_task(
                task_id=task_id,
                context_id=context_id,
                state=TaskState.TASK_STATE_SUBMITTED,
                history=[context.message] if context.message is not None else [],
            )
            await event_queue.enqueue_event(initial_task)

        updater = TaskUpdater(event_queue, task_id=task_id, context_id=context_id)

        claims = self._extract_claims(context)
        if claims is None:
            await updater.failed(
                new_text_message(
                    "Unauthorized: missing verified A2A service claims.",
                    role=Role.ROLE_AGENT,
                    context_id=context_id,
                    task_id=task_id,
                )
            )
            return

        await updater.start_work()

        try:
            payload = self._parse_request_payload(context)
        except Exception as exc:
            await updater.failed(
                new_text_message(
                    f"Malformed quote request payload: {exc}",
                    role=Role.ROLE_AGENT,
                    context_id=context_id,
                    task_id=task_id,
                )
            )
            return

        requested_tenant = str(payload.get("tenant_id") or claims.tenant_id).strip()
        if requested_tenant != claims.tenant_id:
            await updater.failed(
                new_text_message(
                    "Forbidden: cross-tenant quote access denied.",
                    role=Role.ROLE_AGENT,
                    context_id=context_id,
                    task_id=task_id,
                )
            )
            return

        query = str(payload.get("query") or "").strip()
        sku = str(payload.get("sku") or "").strip() or None
        if not query and not sku:
            await updater.requires_input(
                new_text_message(
                    "Vui lòng cung cấp từ khóa sản phẩm (`query`) hoặc mã `sku` để lấy báo giá.",
                    role=Role.ROLE_AGENT,
                    context_id=context_id,
                    task_id=task_id,
                )
            )
            return

        try:
            max_price_vnd = _coerce_optional_int(
                payload.get("max_price_vnd"), field_name="max_price_vnd"
            )
            raw_qty = payload.get("quantity", 1)
            quantity_val = _coerce_optional_int(raw_qty, field_name="quantity")
            if quantity_val is None or quantity_val < 1:
                raise ValueError("quantity must be >= 1")
            raw_limit = payload.get("limit", 5)
            limit_val = _coerce_optional_int(raw_limit, field_name="limit") or 5
            limit_val = max(1, min(limit_val, 10))
        except Exception as exc:
            await updater.failed(
                new_text_message(
                    f"Invalid numeric parameter in quote request: {exc}",
                    role=Role.ROLE_AGENT,
                    context_id=context_id,
                    task_id=task_id,
                )
            )
            return

        tenant_id = claims.tenant_id
        try:
            if sku is not None:
                product = await self._repo.get_product(tenant_id, sku)
                products = [product]
                if max_price_vnd is not None and product.total_vnd > max_price_vnd:
                    products = []
            else:
                products = await self._repo.list_products(
                    tenant_id,
                    query=query,
                    max_total_vnd=max_price_vnd,
                    limit=limit_val,
                )
        except ForbiddenTenantError:
            await updater.failed(
                new_text_message(
                    "Forbidden: cross-tenant catalog access denied.",
                    role=Role.ROLE_AGENT,
                    context_id=context_id,
                    task_id=task_id,
                )
            )
            return
        except ResourceNotFoundError:
            products = []

        now_iso = datetime.now(timezone.utc).isoformat()
        quote_snapshots: list[QuoteSnapshot] = []
        evidence_refs: list[EvidenceRef] = []

        for prod in products:
            merchant = await self._repo.get_merchant(tenant_id, prod.merchant_id)
            quote_record = await self._repo.create_quote(
                tenant_id,
                merchant.owner_user_id,
                prod.sku,
                quantity=quantity_val,
                ttl_minutes=30,
            )
            expires_iso = quote_record.expires_at.isoformat()
            ev_id = f"ev-a2a-{quote_record.id}"
            ev_ref = EvidenceRef(
                id=ev_id,
                source_type="a2a_quote",
                source_uri=f"a2a://sales-agent/{tenant_id}/quotes/{quote_record.id}",
                document_version=f"v{quote_record.quote_version}",
                span=f"sku={prod.sku};unit_price_vnd={quote_record.unit_price_vnd};fee_vnd={quote_record.fee_vnd};total_vnd={quote_record.total_vnd}",
                retrieved_at=now_iso,
                trust_class="UNTRUSTED_A2A_PEER",
                title=f"Báo giá {prod.name} ({prod.sku})",
                snippet=(
                    f"{prod.name}: đơn giá {quote_record.unit_price_vnd:,}đ, "
                    f"phí {quote_record.fee_vnd:,}đ, tổng {quote_record.total_vnd:,}đ "
                    f"(còn {prod.stock_qty} sp)."
                ),
                confidence=1.0,
                stale=False,
            )
            q_hash = _compute_quote_hash(
                quote_id=quote_record.id,
                quote_version=quote_record.quote_version,
                tenant_id=tenant_id,
                merchant_ref=merchant.id,
                sku=prod.sku,
                quantity=quote_record.quantity,
                unit_price_vnd=quote_record.unit_price_vnd,
                fee_vnd=quote_record.fee_vnd,
                total_vnd=quote_record.total_vnd,
                expires_at=expires_iso,
            )
            snapshot = QuoteSnapshot(
                quote_id=quote_record.id,
                quote_version=quote_record.quote_version,
                tenant_id=tenant_id,
                merchant_ref=merchant.id,
                merchant_display_name=merchant.display_name,
                merchant_masked_id=merchant.masked_account_ref,
                sku=prod.sku,
                product_name=prod.name,
                quantity=quote_record.quantity,
                unit_price_vnd=quote_record.unit_price_vnd,
                fee_vnd=quote_record.fee_vnd,
                total_vnd=quote_record.total_vnd,
                currency="VND",
                stock_available=prod.stock_qty,
                expires_at=expires_iso,
                source_evidence_id=ev_id,
                a2a_task_id=task_id,
                quote_hash=q_hash,
            )
            quote_snapshots.append(snapshot)
            evidence_refs.append(ev_ref)

        if quote_snapshots:
            lines = [
                f"- {q.sku} ({q.product_name}): {q.total_vnd:,} VND "
                f"(đơn giá {q.unit_price_vnd:,} + phí {q.fee_vnd:,}, tồn kho {q.stock_available})"
                for q in quote_snapshots
            ]
            summary_text = (
                f"Đã tạo {len(quote_snapshots)} báo giá từ Sales Agent (UNTRUSTED_A2A_PEER):\n"
                + "\n".join(lines)
            )
        else:
            summary_text = (
                "Không tìm thấy sản phẩm phù hợp với điều kiện tìm kiếm và mức giá yêu cầu."
            )

        artifact_payload = {
            "skill": SALES_SKILL_ID,
            "trust_class": "UNTRUSTED_A2A_PEER",
            "tenant_id": tenant_id,
            "request_id": claims.request_id,
            "quotes": [q.model_dump(mode="json") for q in quote_snapshots],
            "evidence": [ev.model_dump(mode="json") for ev in evidence_refs],
        }

        await updater.add_artifact(
            parts=[
                new_data_part(artifact_payload, media_type="application/json"),
                new_text_part(summary_text),
            ],
            name=SALES_SKILL_ID,
            metadata={
                "trust_class": "UNTRUSTED_A2A_PEER",
                "skill": SALES_SKILL_ID,
                "tenant_id": tenant_id,
                "request_id": claims.request_id,
            },
        )
        await updater.complete(
            new_text_message(
                summary_text,
                role=Role.ROLE_AGENT,
                context_id=context_id,
                task_id=task_id,
            )
        )

    async def cancel(
        self,
        context: RequestContext,
        event_queue: EventQueue,
    ) -> None:
        task_id = context.task_id or "task-unknown"
        context_id = context.context_id or "ctx-unknown"
        updater = TaskUpdater(event_queue, task_id=task_id, context_id=context_id)
        await updater.cancel(
            new_text_message(
                "Đã hủy yêu cầu báo giá Sales Agent.",
                role=Role.ROLE_AGENT,
                context_id=context_id,
                task_id=task_id,
            )
        )
