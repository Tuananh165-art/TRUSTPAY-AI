"""FastAPI proxy routes for AgentPay Guardian seam (proposals, approval, checkout, mock events, audit)."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Annotated, Any, Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Body, Depends, Header, Query, Request, Response, status
from pydantic import BaseModel, Field

from app.clients.guardian_client import (
    GUARDIAN_MODE_MOCK,
    GuardianClient,
    HttpGuardianClient,
    MockGuardianClient,
)
from app.core.auth import get_request_context
from app.core.config import get_settings
from app.core.contracts import ProposalItem, RequestContext
from app.core.errors import ValidationAppError
from app.core.money import validate_vnd
from app.storage.base import RepositoryPort, ResourceNotFoundError
from app.storage.memory_repo import MemoryRepository
from app.tools import personal_tools

router = APIRouter(prefix="/api/v1", tags=["guardian"])


def _get_repo(request: Request) -> RepositoryPort:
    repo = getattr(request.app.state, "repo", None)
    if repo is None:
        repo = MemoryRepository()
        request.app.state.repo = repo
    return repo


def _get_guardian_client(request: Request) -> GuardianClient:
    client = getattr(request.app.state, "guardian_client", None)
    if client is None:
        cfg = get_settings()
        if cfg.PAYMENT_MODE == "mock":
            client = MockGuardianClient(repo=_get_repo(request), settings=cfg)
        else:
            client = HttpGuardianClient(settings=cfg)
        request.app.state.guardian_client = client
    return client


def _attach_mode_headers(
    response: Response,
    *,
    guardian_mode: str = GUARDIAN_MODE_MOCK,
    provider_mode: str = "mock",
) -> None:
    response.headers["X-Guardian-Mode"] = guardian_mode
    response.headers["X-Provider-Mode"] = provider_mode


class CreateProposalPayload(BaseModel):
    order_ref: str = Field(min_length=1)
    quote_ref: str = Field(min_length=1)
    agent_ref: str = Field(default="payment")
    merchant_ref: str | None = None
    items: list[ProposalItem] | None = None
    fee_vnd: int | None = None


class ApprovalActionPayload(BaseModel):
    expected_version: int = Field(ge=1)
    canonical_terms_hash: str = Field(min_length=1)
    nonce: str = Field(min_length=1)
    reason: str | None = None


class RejectActionPayload(BaseModel):
    expected_version: int | None = Field(default=None, ge=1)
    canonical_terms_hash: str | None = None
    nonce: str | None = None
    reason: str | None = None


class CheckoutPayload(BaseModel):
    simulate_timeout: bool = False


class MockPaymentEventPayload(BaseModel):
    target_state: Literal["PAID", "FAILED", "CANCELLED", "UNKNOWN"] = "PAID"
    reason_code: str | None = None
    event_id: str | None = None
    amount_vnd: int | None = None


@router.post("/guardian/proposals", status_code=status.HTTP_201_CREATED)
async def create_guardian_proposal(
    request: Request,
    response: Response,
    payload: CreateProposalPayload,
    ctx: Annotated[RequestContext, Depends(get_request_context)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> dict[str, Any]:
    repo = _get_repo(request)
    guardian = _get_guardian_client(request)

    try:
        order = await repo.get_order(ctx.tenant_id, ctx.user_id, payload.order_ref)
        merchant = await repo.get_merchant(ctx.tenant_id, order.merchant_id)
        items = [
            ProposalItem(
                sku=it.sku,
                name=it.product_name,
                quantity=it.quantity,
                unit_price_vnd=it.unit_price_vnd,
                line_total_vnd=it.line_total_vnd,
            )
            for it in order.items
        ]
        merchant_ref = order.merchant_id
        merchant_masked = merchant.masked_account_ref
        fee_vnd = order.fee_vnd
        quote_version = order.quote_version
        source_ev_ids = [f"ev-order-{order.id}", f"ev-{payload.quote_ref}"]
    except ResourceNotFoundError:
        if not payload.items or not payload.merchant_ref:
            raise
        items = payload.items
        merchant_ref = payload.merchant_ref
        merchant_masked = None
        fee_vnd = validate_vnd(payload.fee_vnd if payload.fee_vnd is not None else 0)
        quote_version = 1
        source_ev_ids = [f"ev-{payload.quote_ref}"]

    bundle = await guardian.create_proposal(
        ctx,
        order_ref=payload.order_ref,
        quote_ref=payload.quote_ref,
        merchant_ref=merchant_ref,
        items=items,
        fee_vnd=fee_vnd,
        agent_ref=payload.agent_ref,
        quote_version=quote_version,
        merchant_masked_id=merchant_masked,
        source_evidence_ids=source_ev_ids,
        idempotency_key=idempotency_key,
    )
    _attach_mode_headers(
        response,
        guardian_mode=bundle.guardian_mode,
        provider_mode=bundle.provider_mode,
    )
    return bundle.proposal.model_dump(mode="json")


@router.get("/guardian/proposals/{proposal_id}")
async def get_guardian_proposal(
    request: Request,
    response: Response,
    proposal_id: str,
    ctx: Annotated[RequestContext, Depends(get_request_context)],
) -> dict[str, Any]:
    guardian = _get_guardian_client(request)
    bundle = await guardian.get_proposal(ctx, proposal_id)
    _attach_mode_headers(
        response,
        guardian_mode=bundle.guardian_mode,
        provider_mode=bundle.provider_mode,
    )
    return bundle.model_dump(mode="json")


@router.post("/guardian/proposals/{proposal_id}/approve")
async def approve_guardian_proposal(
    request: Request,
    response: Response,
    proposal_id: str,
    payload: ApprovalActionPayload,
    ctx: Annotated[RequestContext, Depends(get_request_context)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> dict[str, Any]:
    guardian = _get_guardian_client(request)
    bundle = await guardian.approve_proposal(
        ctx,
        proposal_id,
        expected_version=payload.expected_version,
        canonical_terms_hash=payload.canonical_terms_hash,
        idempotency_key=idempotency_key,
        nonce=payload.nonce,
        reason=payload.reason,
    )
    _attach_mode_headers(
        response,
        guardian_mode=bundle.guardian_mode,
        provider_mode=bundle.provider_mode,
    )
    return bundle.model_dump(mode="json")


@router.post("/guardian/proposals/{proposal_id}/reject")
async def reject_guardian_proposal(
    request: Request,
    response: Response,
    proposal_id: str,
    ctx: Annotated[RequestContext, Depends(get_request_context)],
    payload: RejectActionPayload = Body(default_factory=RejectActionPayload),
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> dict[str, Any]:
    guardian = _get_guardian_client(request)
    bundle = await guardian.reject_proposal(
        ctx,
        proposal_id,
        expected_version=payload.expected_version,
        canonical_terms_hash=payload.canonical_terms_hash,
        idempotency_key=idempotency_key,
        reason=payload.reason,
    )
    _attach_mode_headers(
        response,
        guardian_mode=bundle.guardian_mode,
        provider_mode=bundle.provider_mode,
    )
    return bundle.model_dump(mode="json")


@router.post("/guardian/proposals/{proposal_id}/evaluate")
async def evaluate_guardian_proposal(
    request: Request,
    response: Response,
    proposal_id: str,
    ctx: Annotated[RequestContext, Depends(get_request_context)],
) -> dict[str, Any]:
    guardian = _get_guardian_client(request)
    decision = await guardian.evaluate_proposal(ctx, proposal_id)
    _attach_mode_headers(
        response,
        guardian_mode=getattr(guardian, "guardian_mode", GUARDIAN_MODE_MOCK),
        provider_mode=getattr(guardian, "provider_mode", "mock"),
    )
    return decision.model_dump(mode="json")


@router.post("/guardian/payments/{payment_id}/checkout")
async def initiate_guardian_checkout(
    request: Request,
    response: Response,
    payment_id: str,
    ctx: Annotated[RequestContext, Depends(get_request_context)],
    payload: CheckoutPayload | None = Body(default=None),
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> dict[str, Any]:
    guardian = _get_guardian_client(request)
    simulate_timeout = bool(payload.simulate_timeout) if payload is not None else False
    payment_status = await guardian.initiate_checkout(
        ctx,
        payment_id,
        idempotency_key=idempotency_key,
        simulate_timeout=simulate_timeout,
    )
    _attach_mode_headers(
        response,
        guardian_mode=getattr(guardian, "guardian_mode", GUARDIAN_MODE_MOCK),
        provider_mode=payment_status.provider_mode,
    )
    return payment_status.model_dump(mode="json")


@router.get("/guardian/payments/{payment_id}")
async def get_guardian_payment(
    request: Request,
    response: Response,
    payment_id: str,
    ctx: Annotated[RequestContext, Depends(get_request_context)],
) -> dict[str, Any]:
    guardian = _get_guardian_client(request)
    payment_status = await guardian.get_payment_status(ctx, payment_id)
    _attach_mode_headers(
        response,
        guardian_mode=getattr(guardian, "guardian_mode", GUARDIAN_MODE_MOCK),
        provider_mode=payment_status.provider_mode,
    )
    return payment_status.model_dump(mode="json")


@router.post("/guardian/payments/{payment_id}/mock-event")
async def apply_mock_payment_event(
    request: Request,
    response: Response,
    payment_id: str,
    payload: MockPaymentEventPayload,
    ctx: Annotated[RequestContext, Depends(get_request_context)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> dict[str, Any]:
    guardian = _get_guardian_client(request)
    repo = _get_repo(request)

    current = await guardian.get_payment_status(ctx, payment_id)
    amount_vnd = (
        validate_vnd(payload.amount_vnd, field_name="amount_vnd")
        if payload.amount_vnd is not None
        else current.amount_vnd
    )
    event_id = payload.event_id or idempotency_key or f"evt-{uuid.uuid4().hex[:12]}"

    updated = await guardian.process_mock_provider_event(
        ctx,
        payment_id,
        event_id=event_id,
        amount_vnd=amount_vnd,
        outcome=payload.target_state,
        reason_code=payload.reason_code,
    )

    # Best-effort sync of canonical order status and idempotent post-PAID reminder (T27)
    if updated.state == "PAID":
        try:
            order = await repo.get_order(ctx.tenant_id, ctx.user_id, updated.order_ref)
            if order.status != "PAID":
                await repo.update_order_status(
                    ctx.tenant_id,
                    ctx.user_id,
                    order.id,
                    new_status="PAID",
                    expected_version=order.version,
                    idempotency_key=f"order-paid:{updated.payment_id}:{event_id}",
                )
        except Exception:
            pass
        try:
            tz_name = ctx.timezone or "Asia/Ho_Chi_Minh"
            due_dt = (
                datetime.now(ZoneInfo(tz_name)) + timedelta(days=2)
            ).replace(hour=9, minute=0, second=0, microsecond=0)
            await personal_tools.create_paid_order_reminder(
                ctx,
                repo,
                order_id=updated.order_ref,
                payment_id=updated.payment_id,
                due_at_iso=due_dt.isoformat(),
                tz=tz_name,
            )
        except Exception:
            pass

    _attach_mode_headers(
        response,
        guardian_mode=getattr(guardian, "guardian_mode", GUARDIAN_MODE_MOCK),
        provider_mode=updated.provider_mode,
    )
    return updated.model_dump(mode="json")


@router.post("/guardian/authorizations/{auth_id}/revoke")
async def revoke_guardian_authorization(
    request: Request,
    response: Response,
    auth_id: str,
    ctx: Annotated[RequestContext, Depends(get_request_context)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> dict[str, Any]:
    guardian = _get_guardian_client(request)
    outcome = await guardian.revoke_authorization(
        ctx, auth_id, idempotency_key=idempotency_key
    )
    _attach_mode_headers(
        response,
        guardian_mode=outcome.guardian_mode,
        provider_mode=getattr(guardian, "provider_mode", "mock"),
    )
    return outcome.model_dump(mode="json")


@router.get("/audit")
async def list_audit_events(
    request: Request,
    response: Response,
    ctx: Annotated[RequestContext, Depends(get_request_context)],
    limit: int = Query(default=50, ge=1, le=100),
) -> dict[str, Any]:
    guardian = _get_guardian_client(request)
    events = await guardian.list_audit_events(ctx, limit=limit)
    g_mode = getattr(guardian, "guardian_mode", GUARDIAN_MODE_MOCK)
    _attach_mode_headers(
        response,
        guardian_mode=g_mode,
        provider_mode=getattr(guardian, "provider_mode", "mock"),
    )
    return {
        "items": [evt.model_dump(mode="json") for evt in events],
        "count": len(events),
        "guardian_mode": g_mode,
    }
