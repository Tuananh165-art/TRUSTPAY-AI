"""Shopping domain tools (B02): catalog search, product detail, quote comparison, cart draft.

All pricing calculations use deterministic integer VND. Never initiates payments.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any

from app.core.contracts import (
    AgentFact,
    AgentProposalRef,
    EvidenceRef,
    QuoteSnapshot,
    RequestContext,
)
from app.core.errors import ValidationAppError
from app.core.money import validate_vnd
from app.storage.base import OrderItemInput, ProductRecord, RepositoryPort, utc_now


def _fold_tokens(text: str) -> set[str]:
    nfd = unicodedata.normalize("NFD", text or "")
    folded = "".join(ch for ch in nfd if unicodedata.category(ch) != "Mn")
    folded = folded.replace("đ", "d").replace("Đ", "D").lower()
    return {tok for tok in re.findall(r"[\w]+", folded) if len(tok) >= 2}


def _product_evidence(prod: ProductRecord, retrieved_at: str) -> EvidenceRef:
    total_vnd = validate_vnd(prod.unit_price_vnd + prod.fee_vnd, field_name="total_vnd")
    return EvidenceRef(
        id=f"ev-cat-{prod.sku.lower()}",
        source_type="catalog_product",
        source_uri=prod.source_uri,
        document_version=f"v{prod.version}",
        span=(
            f"sku={prod.sku};unit_price_vnd={prod.unit_price_vnd};"
            f"fee_vnd={prod.fee_vnd};total_vnd={total_vnd};stock={prod.stock_qty}"
        ),
        retrieved_at=retrieved_at,
        trust_class="TRUSTED_INTERNAL",
        title=prod.name,
        snippet=(
            f"{prod.name} ({prod.sku}): giá {prod.unit_price_vnd:,} VND + "
            f"phí {prod.fee_vnd:,} VND = {total_vnd:,} VND, còn {prod.stock_qty} sp."
        ),
    )


def _serialize_product(prod: ProductRecord, evidence_id: str) -> dict[str, Any]:
    total_vnd = validate_vnd(prod.unit_price_vnd + prod.fee_vnd, field_name="total_vnd")
    return {
        "product_id": prod.id,
        "sku": prod.sku,
        "name": prod.name,
        "category": prod.category,
        "description": prod.description,
        "tenant_id": prod.tenant_id,
        "merchant_ref": prod.merchant_id,
        "unit_price_vnd": prod.unit_price_vnd,
        "fee_vnd": prod.fee_vnd,
        "total_vnd": total_vnd,
        "currency": "VND",
        "stock_available": prod.stock_qty,
        "version": prod.version,
        "source_uri": prod.source_uri,
        "freshness": prod.updated_at.isoformat(),
        "evidence_id": evidence_id,
        "metadata": prod.metadata,
    }


async def search_catalog(
    ctx: RequestContext,
    repo: RepositoryPort,
    query: str = "",
    max_price_vnd: int | None = None,
) -> dict[str, Any]:
    """Search tenant-scoped catalog returning at most 3 fee-inclusive products sorted by relevance & price."""
    if max_price_vnd is not None:
        max_price_vnd = validate_vnd(max_price_vnd, field_name="max_price_vnd")

    candidates = await repo.list_products(
        ctx.tenant_id,
        query=query.strip() or None,
        max_total_vnd=max_price_vnd,
        limit=20,
    )
    q_tokens = _fold_tokens(query)

    def _sort_key(prod: ProductRecord) -> tuple[int, int, str]:
        hay = _fold_tokens(f"{prod.sku} {prod.name} {prod.category} {prod.description}")
        overlap = len(q_tokens & hay) if q_tokens else 0
        return (-overlap, prod.total_vnd, prod.sku)

    candidates.sort(key=_sort_key)
    top_products = candidates[:3]
    now_iso = utc_now().isoformat()

    items: list[dict[str, Any]] = []
    evidence: list[EvidenceRef] = []
    facts: list[AgentFact] = []
    for prod in top_products:
        ev = _product_evidence(prod, now_iso)
        evidence.append(ev)
        item = _serialize_product(prod, ev.id)
        items.append(item)
        facts.append(
            AgentFact(
                key=f"product_total_vnd:{prod.sku}",
                value=item["total_vnd"],
                unit="VND",
                evidence_ids=[ev.id],
            )
        )

    return {
        "items": items,
        "count": len(items),
        "evidence": evidence,
        "facts": facts,
        "warnings": [] if items else ["Không tìm thấy sản phẩm phù hợp trong danh mục."],
    }


async def get_product(
    ctx: RequestContext, repo: RepositoryPort, product_id: str
) -> dict[str, Any]:
    """Fetch a single tenant-authorized product with EvidenceRef."""
    prod = await repo.get_product(ctx.tenant_id, product_id)
    now_iso = utc_now().isoformat()
    ev = _product_evidence(prod, now_iso)
    return {
        "product": _serialize_product(prod, ev.id),
        "evidence": [ev],
        "facts": [
            AgentFact(
                key=f"product_total_vnd:{prod.sku}",
                value=validate_vnd(prod.unit_price_vnd + prod.fee_vnd),
                unit="VND",
                evidence_ids=[ev.id],
            )
        ],
    }


def compare_quotes(
    quotes: list[QuoteSnapshot | dict[str, Any]],
    *,
    per_tx_cap_vnd: int | None = None,
    available_vnd: int | None = None,
) -> dict[str, Any]:
    """Deterministically compare candidate quotes on fee-inclusive integer VND totals."""
    if per_tx_cap_vnd is not None:
        per_tx_cap_vnd = validate_vnd(per_tx_cap_vnd, field_name="per_tx_cap_vnd")
    if available_vnd is not None:
        available_vnd = validate_vnd(available_vnd, field_name="available_vnd")

    compared: list[dict[str, Any]] = []
    for raw in quotes:
        q = raw.model_dump(mode="json") if isinstance(raw, QuoteSnapshot) else dict(raw)
        qty = int(q.get("quantity", 1))
        unit_price = validate_vnd(q["unit_price_vnd"], field_name="unit_price_vnd")
        fee = validate_vnd(q.get("fee_vnd", 0), field_name="fee_vnd")
        total = validate_vnd(unit_price * qty + fee, field_name="total_vnd")
        stock = int(q.get("stock_available", 0))

        within_cap = per_tx_cap_vnd is None or total <= per_tx_cap_vnd
        within_budget = available_vnd is None or total <= available_vnd
        eligible = stock >= qty and within_cap and within_budget
        reason = "PASS"
        if stock < qty:
            reason = "OUT_OF_STOCK"
        elif not within_cap:
            reason = "PER_TX_CAP_EXCEEDED"
        elif not within_budget:
            reason = "BUDGET_EXCEEDED"

        compared.append(
            {
                "quote_id": q.get("quote_id", ""),
                "sku": q["sku"],
                "product_name": q.get("product_name", q["sku"]),
                "merchant_ref": q.get("merchant_ref", ""),
                "quantity": qty,
                "unit_price_vnd": unit_price,
                "fee_vnd": fee,
                "total_vnd": total,
                "stock_available": stock,
                "within_cap": within_cap,
                "within_budget": within_budget,
                "eligible": eligible,
                "policy_hint": reason,
                "source_evidence_id": q.get("source_evidence_id", ""),
            }
        )

    compared.sort(key=lambda row: (not row["eligible"], row["total_vnd"], row["sku"]))
    recommended = next((row for row in compared if row["eligible"]), None)
    return {
        "compared": compared,
        "recommended": recommended,
        "count": len(compared),
    }


async def draft_cart(
    ctx: RequestContext,
    repo: RepositoryPort,
    items: list[OrderItemInput | dict[str, Any]],
    *,
    quote_id: str | None = None,
    idempotency_key: str | None = None,
) -> dict[str, Any]:
    """Create a DRAFT order in RepositoryPort from validated cart items (never pays)."""
    if not items:
        raise ValidationAppError("Cart must contain at least one item")

    normalized_inputs: list[OrderItemInput] = []
    for raw in items:
        if isinstance(raw, OrderItemInput):
            normalized_inputs.append(raw)
        else:
            ref = str(raw.get("product_id_or_sku") or raw.get("sku") or raw.get("product_id") or "")
            qty = int(raw.get("quantity", 1))
            if not ref:
                raise ValidationAppError("Cart item missing product_id_or_sku")
            normalized_inputs.append(OrderItemInput(product_id_or_sku=ref, quantity=qty))

    first_prod = await repo.get_product(ctx.tenant_id, normalized_inputs[0].product_id_or_sku)
    if quote_id is None:
        quote = await repo.create_quote(
            ctx.tenant_id,
            ctx.user_id,
            first_prod.id,
            quantity=normalized_inputs[0].quantity,
        )
        quote_id = quote.id

    order = await repo.create_order_draft(
        ctx.tenant_id,
        ctx.user_id,
        first_prod.merchant_id,
        normalized_inputs,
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
        title=f"Đơn nháp {order.id}",
        snippet=f"Đơn hàng {order.id} ({order.status}): tổng {order.total_vnd:,} VND.",
    )
    return {
        "order": order.model_dump(mode="json"),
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
