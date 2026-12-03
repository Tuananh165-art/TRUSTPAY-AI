"""FastAPI domain routes for Commerce & Sales (catalog, order drafts, order confirm, inventory)."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, Query, Request, status
from pydantic import BaseModel, Field

from app.core.auth import get_request_context
from app.core.contracts import RequestContext
from app.core.errors import ValidationAppError
from app.core.redaction import redact_string
from app.rag.tavily_tool import build_google_shopping_url
from app.storage.base import OrderItemInput, OrderRecord, RepositoryPort, ResourceNotFoundError
from app.storage.memory_repo import MemoryRepository
from app.tools import sales_tools, shopping_tools

router = APIRouter(prefix="/api/v1", tags=["commerce"])


def _get_repo(request: Request) -> RepositoryPort:
    repo = getattr(request.app.state, "repo", None)
    if repo is None:
        repo = MemoryRepository()
        request.app.state.repo = repo
    return repo


class OrderItemPayload(BaseModel):
    product_id_or_sku: str | None = None
    sku: str | None = None
    quantity: int = Field(default=1, ge=1)


class CreateOrderDraftPayload(BaseModel):
    quote_ref: str | None = None
    quote_id: str | None = None
    sku: str | None = None
    quantity: int = Field(default=1, ge=1)
    merchant_id: str | None = None
    items: list[OrderItemPayload] | None = None
    note: str | None = None


class ConfirmOrderPayload(BaseModel):
    expected_version: int = Field(ge=1)


def _serialize_order(
    ctx: RequestContext,
    order: OrderRecord,
    *,
    note: str | None = None,
) -> dict[str, Any]:
    preview = sales_tools.draft_customer_reply(ctx, order, note=note)
    data = order.model_dump(mode="json")
    data["order_id"] = order.id
    data["user_id"] = order.buyer_user_id
    data["merchant_ref"] = order.merchant_id
    data["customer_reply_preview_vi"] = preview["reply_text_vi"]
    return data


@router.get("/catalog/products")
async def list_catalog_products(
    request: Request,
    ctx: Annotated[RequestContext, Depends(get_request_context)],
    q: str = Query(default=""),
    max_price_vnd: int | None = Query(default=None, ge=0),
    limit: int = Query(default=10, ge=1, le=50),
) -> dict[str, Any]:
    repo = _get_repo(request)
    products = await repo.list_products(
        ctx.tenant_id,
        query=q.strip() or None,
        max_total_vnd=max_price_vnd,
        limit=limit,
    )
    items = [
        {
            "product_id": p.id,
            "sku": p.sku,
            "name": p.name,
            "tenant_id": p.tenant_id,
            "merchant_ref": p.merchant_id,
            "unit_price_vnd": p.unit_price_vnd,
            "fee_vnd": p.fee_vnd,
            "total_vnd": p.total_vnd,
            "stock_available": p.stock_qty,
            "currency": p.currency,
            "category": p.category,
            "version": p.version,
            "source_uri": p.source_uri,
            "freshness": p.updated_at.isoformat(),
        }
        for p in products
    ]
    return {"items": items, "count": len(items)}


@router.get("/commerce/web-search")
async def search_commerce_web(
    request: Request,
    ctx: Annotated[RequestContext, Depends(get_request_context)],
    q: str = Query(min_length=1, max_length=200),
    max_price_vnd: int | None = Query(default=None, ge=0),
) -> dict[str, Any]:
    tavily_tool = getattr(request.app.state, "tavily_tool", None)
    if tavily_tool is None:
        return {
            "status": "unavailable",
            "query": q,
            "google_shopping_url": build_google_shopping_url(redact_string(q)),
            "items": [],
            "evidence": [],
            "provider_mode": "offline",
        }
    res = await tavily_tool.search_products(
        q,
        max_price_vnd=max_price_vnd,
        tenant_id=ctx.tenant_id,
        locale=ctx.locale,
    )
    res["evidence"] = [
        ev.model_dump(mode="json") if hasattr(ev, "model_dump") else ev
        for ev in res.get("evidence", [])
    ]
    return res


@router.get("/sales/inventory")
async def get_sales_inventory(
    request: Request,
    ctx: Annotated[RequestContext, Depends(get_request_context)],
    sku: str | None = Query(default=None),
) -> dict[str, Any]:
    repo = _get_repo(request)
    result = await sales_tools.get_inventory(ctx, repo, sku=sku)
    return {
        "items": result["items"],
        "count": result["count"],
        "evidence": [ev.model_dump(mode="json") for ev in result["evidence"]],
    }


@router.post("/orders/drafts", status_code=status.HTTP_201_CREATED)
async def create_order_draft(
    request: Request,
    payload: CreateOrderDraftPayload,
    ctx: Annotated[RequestContext, Depends(get_request_context)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> dict[str, Any]:
    repo = _get_repo(request)
    order_items: list[OrderItemInput] = []
    if payload.items:
        for it in payload.items:
            ref = (it.product_id_or_sku or it.sku or "").strip()
            if not ref:
                raise ValidationAppError("Each order item must specify product_id_or_sku or sku")
            order_items.append(OrderItemInput(product_id_or_sku=ref, quantity=it.quantity))
    elif payload.sku:
        order_items.append(OrderItemInput(product_id_or_sku=payload.sku.strip(), quantity=payload.quantity))
    else:
        raise ValidationAppError("Order draft requires sku or items")

    quote_ref = payload.quote_id or payload.quote_ref
    resolved_quote_id: str | None = None
    if quote_ref:
        try:
            q = await repo.get_quote(ctx.tenant_id, quote_ref)
            resolved_quote_id = q.id
        except ResourceNotFoundError:
            resolved_quote_id = None

    merchant_id = payload.merchant_id
    if not merchant_id:
        prod = await repo.get_product(ctx.tenant_id, order_items[0].product_id_or_sku)
        merchant_id = prod.merchant_id

    order = await repo.create_order_draft(
        ctx.tenant_id,
        ctx.user_id,
        merchant_id,
        order_items,
        quote_id=resolved_quote_id,
        idempotency_key=idempotency_key,
    )
    return _serialize_order(ctx, order, note=payload.note)


@router.post("/orders/{order_id}/confirm")
async def confirm_order(
    request: Request,
    order_id: str,
    payload: ConfirmOrderPayload,
    ctx: Annotated[RequestContext, Depends(get_request_context)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> dict[str, Any]:
    repo = _get_repo(request)
    order = await repo.confirm_order(
        ctx.tenant_id,
        ctx.user_id,
        order_id,
        expected_version=payload.expected_version,
        idempotency_key=idempotency_key,
    )
    return _serialize_order(ctx, order)


@router.get("/orders")
async def list_orders(
    request: Request,
    ctx: Annotated[RequestContext, Depends(get_request_context)],
) -> dict[str, Any]:
    repo = _get_repo(request)
    orders = await repo.list_orders(ctx.tenant_id, ctx.user_id)
    return {"items": [_serialize_order(ctx, o) for o in orders], "count": len(orders)}


@router.get("/orders/{order_id}")
async def get_order(
    request: Request,
    order_id: str,
    ctx: Annotated[RequestContext, Depends(get_request_context)],
) -> dict[str, Any]:
    repo = _get_repo(request)
    order = await repo.get_order(ctx.tenant_id, ctx.user_id, order_id)
    return _serialize_order(ctx, order)
