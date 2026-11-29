"""Payment domain tools (B04): READ & PROPOSE ONLY via GuardianClient.

STRICT SECURITY INVARIANT:
- NEVER holds payment provider credentials or executes payments.
- Only drafts proposals, requests Guardian evaluation, and reads authoritative status.
"""

from __future__ import annotations

from typing import Any

from app.clients.guardian_client import GuardianClient
from app.core.contracts import AgentProposalRef, EvidenceRef, ProposalItem, RequestContext
from app.core.errors import ValidationAppError
from app.storage.base import RepositoryPort, utc_now


async def list_orders(ctx: RequestContext, repo: RepositoryPort) -> dict[str, Any]:
    """List tenant/user-authorized orders."""
    orders = await repo.list_orders(ctx.tenant_id, ctx.user_id)
    now_iso = utc_now().isoformat()
    evidence = [
        EvidenceRef(
            id=f"ev-order-{o.id}",
            source_type="order_record",
            source_uri=f"order://{o.tenant_id}/{o.id}",
            document_version=f"v{o.version}",
            span=f"status={o.status};total_vnd={o.total_vnd}",
            retrieved_at=now_iso,
            trust_class="TRUSTED_INTERNAL",
            title=f"Đơn hàng {o.id}",
            snippet=f"Đơn hàng {o.id}: trạng thái {o.status}, tổng {o.total_vnd:,} VND.",
        )
        for o in orders
    ]
    return {
        "items": [o.model_dump(mode="json") for o in orders],
        "count": len(orders),
        "evidence": evidence,
    }


async def draft_payment_proposal(
    ctx: RequestContext,
    repo: RepositoryPort,
    guardian_client: GuardianClient,
    order_id: str,
    *,
    quote_ref: str | None = None,
    idempotency_key: str | None = None,
) -> dict[str, Any]:
    """Create an immutable server-hashed payment proposal via GuardianClient (PROPOSE only)."""
    order = await repo.get_order(ctx.tenant_id, ctx.user_id, order_id)
    if not order.items:
        raise ValidationAppError("Cannot create payment proposal for an empty order")

    merchant = await repo.get_merchant(ctx.tenant_id, order.merchant_id)
    resolved_quote_ref = quote_ref or order.quote_id or f"quote-{order.items[0].sku.lower()}"

    proposal_items = [
        ProposalItem(
            sku=it.sku,
            name=it.product_name,
            quantity=it.quantity,
            unit_price_vnd=it.unit_price_vnd,
            line_total_vnd=it.line_total_vnd,
        )
        for it in order.items
    ]
    source_ev_ids = [f"ev-order-{order.id}"]
    if resolved_quote_ref:
        source_ev_ids.append(f"ev-{resolved_quote_ref}")

    bundle = await guardian_client.create_proposal(
        ctx,
        order_ref=order.id,
        quote_ref=resolved_quote_ref,
        merchant_ref=order.merchant_id,
        items=proposal_items,
        fee_vnd=order.fee_vnd,
        agent_ref="payment",
        quote_version=order.quote_version,
        merchant_masked_id=merchant.masked_account_ref,
        source_evidence_ids=source_ev_ids,
        idempotency_key=idempotency_key,
    )

    return {
        "proposal": bundle.proposal.model_dump(mode="json"),
        "decision": bundle.decision.model_dump(mode="json"),
        "guardian_mode": bundle.guardian_mode,
        "provider_mode": bundle.provider_mode,
        "review_url": f"/review/{bundle.proposal.proposal_id}",
        "requires_human_approval": True,
        "proposals": [
            AgentProposalRef(
                type="payment_proposal",
                resource_ref=bundle.proposal.proposal_id,
                version=bundle.proposal.version,
                requires_confirmation=True,
            )
        ],
        "evidence": bundle.decision.evidence_refs,
    }


async def request_guardian_review(
    ctx: RequestContext,
    guardian_client: GuardianClient,
    proposal_id: str,
) -> dict[str, Any]:
    """Fetch current Guardian review snapshot & deterministic policy decision (0 provider calls)."""
    bundle = await guardian_client.get_proposal(ctx, proposal_id)
    decision = await guardian_client.evaluate_proposal(ctx, proposal_id)
    return {
        "proposal": bundle.proposal.model_dump(mode="json"),
        "decision": decision.model_dump(mode="json"),
        "guardian_mode": bundle.guardian_mode,
        "provider_mode": bundle.provider_mode,
        "review_url": f"/review/{bundle.proposal.proposal_id}",
        "evidence": decision.evidence_refs,
    }


async def get_payment_status(
    ctx: RequestContext,
    guardian_client: GuardianClient,
    payment_id: str,
) -> dict[str, Any]:
    """Read authoritative payment status from AgentPay Guardian."""
    status = await guardian_client.get_payment_status(ctx, payment_id)
    return {
        "payment_status": status.model_dump(mode="json"),
        "guardian_mode": getattr(guardian_client, "guardian_mode", "MOCK_GUARDIAN_FIXTURE"),
        "provider_mode": status.provider_mode,
    }
