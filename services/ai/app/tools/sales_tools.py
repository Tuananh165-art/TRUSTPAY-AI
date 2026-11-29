"""Sales domain tools (B02): merchant KB search, tenant-strict inventory, order draft/confirm, reply preview."""

from __future__ import annotations

from typing import Any

from app.core.contracts import AgentProposalRef, EvidenceRef, RequestContext
from app.core.errors import ValidationAppError
from app.storage.base import (
    ForbiddenTenantError,
    OrderItemInput,
    OrderRecord,
    RepositoryPort,
    utc_now,
)


async def search_merchant_kb(
    ctx: RequestContext,
    repo: RepositoryPort,
    query: str,
    *,
    limit: int = 5,
) -> dict[str, Any]:
    """Search merchant catalog & private merchant KB strictly within caller ACL."""
    hits = await repo.search_knowledge_hybrid(
        ctx.tenant_id,
        ctx.user_id,
        query_text=query,
        namespaces=["merchant_catalog", "private_merchant", "public_faq"],
        include_public=True,
        limit=max(1, min(limit, 10)),
    )
    now_iso = utc_now().isoformat()
    evidence = [
        EvidenceRef(
            id=f"ev-kb-{hit.chunk_id}",
            source_type="knowledge_chunk",
            source_uri=hit.source_uri,
            document_version=f"v{hit.version}",
            span=f"chunk={hit.chunk_id};section={hit.section};chars={hit.char_start}-{hit.char_end}",
            retrieved_at=now_iso,
            trust_class="TRUSTED_INTERNAL",
            title=hit.title,
            snippet=hit.content[:240],
        )
        for hit in hits
    ]
    return {
        "hits": [h.model_dump(mode="json") for h in hits],
        "evidence": evidence,
        "count": len(hits),
    }


async def get_inventory(
    ctx: RequestContext,
    repo: RepositoryPort,
    sku: str | None = None,
) -> dict[str, Any]:
    """Fetch merchant inventory strictly enforcing merchant role & tenant A/B isolation (403)."""
    if ctx.role not in {"merchant", "reviewer", "service"}:
        raise ForbiddenTenantError(
            "Only merchant or authorized reviewer roles may access merchant inventory",
            details={"role": ctx.role, "tenant_id": ctx.tenant_id},
        )

    now_iso = utc_now().isoformat()
    if sku:
        # repo.get_product raises ForbiddenTenantError (403) if SKU belongs to another tenant
        prod = await repo.get_product(ctx.tenant_id, sku)
        merchant = await repo.get_merchant(ctx.tenant_id, prod.merchant_id)
        if ctx.role == "merchant" and merchant.owner_user_id != ctx.user_id:
            raise ForbiddenTenantError(
                "Merchant does not own this product SKU",
                details={"sku": sku},
            )
        products = [prod]
    else:
        all_prods = await repo.list_products(ctx.tenant_id, limit=50)
        if ctx.role == "merchant":
            products = []
            for prod in all_prods:
                merchant = await repo.get_merchant(ctx.tenant_id, prod.merchant_id)
                if merchant.owner_user_id == ctx.user_id:
                    products.append(prod)
        else:
            products = all_prods

    items: list[dict[str, Any]] = []
    evidence: list[EvidenceRef] = []
    for prod in products:
        ev = EvidenceRef(
            id=f"ev-inv-{prod.sku.lower()}",
            source_type="catalog_product",
            source_uri=prod.source_uri,
            document_version=f"v{prod.version}",
            span=f"sku={prod.sku};stock={prod.stock_qty};total_vnd={prod.total_vnd}",
            retrieved_at=now_iso,
            trust_class="TRUSTED_INTERNAL",
            title=prod.name,
            snippet=f"Tồn kho {prod.sku}: {prod.stock_qty} sp, giá {prod.total_vnd:,} VND.",
        )
        evidence.append(ev)
        items.append(
            {
                "product_id": prod.id,
                "sku": prod.sku,
                "name": prod.name,
                "merchant_id": prod.merchant_id,
                "tenant_id": prod.tenant_id,
                "stock_qty": prod.stock_qty,
                "unit_price_vnd": prod.unit_price_vnd,
                "fee_vnd": prod.fee_vnd,
                "total_vnd": prod.total_vnd,
                "version": prod.version,
                "evidence_id": ev.id,
            }
        )

    return {"items": items, "count": len(items), "evidence": evidence}


async def draft_order(
    ctx: RequestContext,
    repo: RepositoryPort,
    quote_id: str | None,
    items: list[OrderItemInput | dict[str, Any]],
    *,
    merchant_id: str | None = None,
    idempotency_key: str | None = None,
) -> dict[str, Any]:
    """Create a DRAFT order from quote_id and/or items (never confirms or pays automatically)."""
    if not items:
        raise ValidationAppError("Order draft requires at least one item")

    normalized_items: list[OrderItemInput] = []
    for raw in items:
        if isinstance(raw, OrderItemInput):
            normalized_items.append(raw)
        else:
            ref = str(raw.get("product_id_or_sku") or raw.get("sku") or raw.get("product_id") or "")
            qty = int(raw.get("quantity", 1))
            if not ref:
                raise ValidationAppError("Order item missing product_id_or_sku / sku")
            normalized_items.append(OrderItemInput(product_id_or_sku=ref, quantity=qty))

    resolved_merchant_id = merchant_id
    if not resolved_merchant_id and quote_id:
        quote = await repo.get_quote(ctx.tenant_id, quote_id)
        resolved_merchant_id = quote.merchant_id
    if not resolved_merchant_id:
        prod = await repo.get_product(ctx.tenant_id, normalized_items[0].product_id_or_sku)
        resolved_merchant_id = prod.merchant_id

    order = await repo.create_order_draft(
        ctx.tenant_id,
        ctx.user_id,
        resolved_merchant_id,
        normalized_items,
        quote_id=quote_id,
        idempotency_key=idempotency_key,
    )
    now_iso = utc_now().isoformat()
    ev = EvidenceRef(
        id=f"ev-order-{order.id}",
        source_type="order_record",
        source_uri=f"order://{order.tenant_id}/{order.id}",
        document_version=f"v{order.version}",
        span=f"status={order.status};total_vnd={order.total_vnd}",
        retrieved_at=now_iso,
        trust_class="TRUSTED_INTERNAL",
        title=f"Đơn hàng nháp {order.id}",
        snippet=f"Đơn {order.id}: {order.subtotal_vnd:,} + phí {order.fee_vnd:,} = {order.total_vnd:,} VND.",
    )
    preview = draft_customer_reply(ctx, order)
    return {
        "order": order.model_dump(mode="json"),
        "customer_reply_preview_vi": preview["reply_text_vi"],
        "evidence": [ev],
        "proposals": [
            AgentProposalRef(
                type="order_draft",
                resource_ref=order.id,
                version=order.version,
                requires_confirmation=True,
            )
        ],
    }


async def confirm_order(
    ctx: RequestContext,
    repo: RepositoryPort,
    order_id: str,
    expected_version: int,
    idempotency_key: str | None = None,
) -> dict[str, Any]:
    """Confirm an order draft once (merchant owner only, optimistic version CAS)."""
    order = await repo.confirm_order(
        ctx.tenant_id,
        ctx.user_id,
        order_id,
        expected_version=expected_version,
        idempotency_key=idempotency_key,
    )
    now_iso = utc_now().isoformat()
    ev = EvidenceRef(
        id=f"ev-order-confirm-{order.id}-v{order.version}",
        source_type="order_record",
        source_uri=f"order://{order.tenant_id}/{order.id}",
        document_version=f"v{order.version}",
        span=f"status={order.status};total_vnd={order.total_vnd}",
        retrieved_at=now_iso,
        trust_class="TRUSTED_INTERNAL",
        title=f"Đơn hàng đã xác nhận {order.id}",
        snippet=f"Đơn {order.id} đã xác nhận (v{order.version}), tổng {order.total_vnd:,} VND.",
    )
    return {
        "order": order.model_dump(mode="json"),
        "evidence": [ev],
    }


def draft_customer_reply(
    ctx: RequestContext,
    order_or_quote: OrderRecord | dict[str, Any],
    *,
    note: str | None = None,
) -> dict[str, Any]:
    """Generate a Vietnamese customer reply preview ONLY (never auto-sends)."""
    data = (
        order_or_quote.model_dump(mode="json")
        if isinstance(order_or_quote, OrderRecord)
        else dict(order_or_quote)
    )
    ref = data.get("id") or data.get("order_id") or data.get("quote_id") or "đơn hàng"
    total_vnd = int(data.get("total_vnd", 0))
    status = str(data.get("status") or "DRAFT")
    items = data.get("items") or []
    item_summary = ", ".join(
        f"{it.get('product_name') or it.get('sku')} x{it.get('quantity', 1)}"
        for it in items
    )
    extra = f" Ghi chú: {note}." if note else ""
    reply_text = (
        f"[Bản nháp — Chưa gửi] Chào bạn, shop đã ghi nhận {ref} "
        f"({item_summary or 'sản phẩm theo báo giá'}) với tổng thanh toán {total_vnd:,} VND "
        f"(trạng thái hiện tại: {status}). Bạn vui lòng kiểm tra và xác nhận trên màn hình Payment Review nếu đồng ý.{extra}"
    )
    return {
        "preview_only": True,
        "auto_sent": False,
        "tenant_id": ctx.tenant_id,
        "reply_text_vi": reply_text,
    }
