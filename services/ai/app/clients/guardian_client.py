"""AgentPay Guardian port (Protocol) + HttpGuardianClient + MockGuardianClient.

Strict M1/M2 Seam:
- AI agents NEVER hold payment provider credentials or execute payments.
- MockGuardianClient implements deterministic PLAN.md v2.0 policy & state invariants
  and tags every result with guardian_mode="MOCK_GUARDIAN_FIXTURE", provider_mode="mock".
- HttpGuardianClient calls M3 GUARDIAN_INTERNAL_URL over HTTP with service auth,
  RequestContext headers, and Idempotency-Key propagation.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Literal, Protocol, runtime_checkable

import httpx
from pydantic import BaseModel, Field

from app.core.config import Settings, get_settings
from app.core.contracts import (
    BudgetSnapshot,
    EvidenceRef,
    GuardianDecision,
    PaymentProposal,
    PaymentStatus,
    ProposalItem,
    RequestContext,
    compute_canonical_terms_hash,
)
from app.core.errors import (
    AuthError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
    ProviderError,
    ValidationAppError,
)
from app.core.money import validate_vnd
from app.core.redaction import redact_value
from app.storage.base import RepositoryPort, utc_now

GUARDIAN_MODE_MOCK = "MOCK_GUARDIAN_FIXTURE"
GUARDIAN_MODE_HTTP = "HTTP_GUARDIAN_M3"
POLICY_VERSION_MOCK = "mock-guardian-fixture-v2.0"

_DEFAULT_BUDGET_VND = 3_000_000
_DEFAULT_SPENT_VND = 600_000
_DEFAULT_RESERVED_VND = 100_000
_DEFAULT_PER_TX_CAP_VND = 1_500_000


class RevocationOutcome(BaseModel):
    authorization_id: str
    revoked: bool
    blocked_future_checkout: bool
    revoked_at: str
    guardian_mode: str = GUARDIAN_MODE_MOCK


class AuditEventRecord(BaseModel):
    audit_id: str
    tenant_id: str
    actor_ref: str
    correlation_id: str
    action: str
    outcome: str
    reason_codes: list[str] = Field(default_factory=list)
    timestamp: str
    authorization_id: str | None = None
    details: dict[str, Any] = Field(default_factory=dict)


class ProposalBundle(BaseModel):
    """Combined proposal, policy decision, and explicit mock/provider mode flags."""

    proposal: PaymentProposal
    decision: GuardianDecision
    guardian_mode: str = GUARDIAN_MODE_MOCK
    provider_mode: Literal["mock", "sepay_sandbox"] = "mock"
    authorization_id: str | None = None
    payment_id: str | None = None
    payment_status: PaymentStatus | None = None


@runtime_checkable
class GuardianClient(Protocol):
    """Port interface between M1/M2 AI services and M3 AgentPay Guardian."""

    async def create_proposal(
        self,
        ctx: RequestContext,
        *,
        order_ref: str,
        quote_ref: str,
        merchant_ref: str,
        items: list[ProposalItem] | list[dict[str, Any]],
        fee_vnd: int,
        agent_ref: str = "payment",
        quote_version: int = 1,
        merchant_masked_id: str | None = None,
        source_evidence_ids: list[str] | None = None,
        idempotency_key: str | None = None,
        ttl_minutes: int = 15,
    ) -> ProposalBundle: ...

    async def get_proposal(
        self, ctx: RequestContext, proposal_id: str
    ) -> ProposalBundle: ...

    async def approve_proposal(
        self,
        ctx: RequestContext,
        proposal_id: str,
        *,
        expected_version: int,
        canonical_terms_hash: str,
        idempotency_key: str | None = None,
        nonce: str | None = None,
        reason: str | None = None,
    ) -> ProposalBundle: ...

    async def reject_proposal(
        self,
        ctx: RequestContext,
        proposal_id: str,
        *,
        expected_version: int | None = None,
        canonical_terms_hash: str | None = None,
        idempotency_key: str | None = None,
        reason: str | None = None,
    ) -> ProposalBundle: ...

    async def evaluate_proposal(
        self, ctx: RequestContext, proposal_id: str
    ) -> GuardianDecision: ...

    async def initiate_checkout(
        self,
        ctx: RequestContext,
        payment_or_proposal_id: str,
        *,
        idempotency_key: str | None = None,
        simulate_timeout: bool = False,
    ) -> PaymentStatus: ...

    async def get_payment_status(
        self, ctx: RequestContext, payment_or_proposal_id: str
    ) -> PaymentStatus: ...

    async def process_mock_provider_event(
        self,
        ctx: RequestContext,
        payment_id: str,
        event_id: str,
        amount_vnd: int,
        outcome: Literal["PAID", "FAILED", "CANCELLED", "UNKNOWN"] = "PAID",
        *,
        reason_code: str | None = None,
    ) -> PaymentStatus: ...

    async def revoke_authorization(
        self,
        ctx: RequestContext,
        authorization_or_proposal_id: str,
        *,
        idempotency_key: str | None = None,
    ) -> RevocationOutcome: ...

    async def list_audit_events(
        self, ctx: RequestContext, *, limit: int = 50
    ) -> list[AuditEventRecord]: ...


@dataclass
class _AuthorizationState:
    authorization_id: str
    proposal_id: str
    tenant_id: str
    user_id: str
    amount_vnd: int
    revoked: bool = False
    blocked_future_checkout: bool = False
    revoked_at: str | None = None
    reserved_active: bool = True


@dataclass
class _StoredProposal:
    proposal: PaymentProposal
    decision: GuardianDecision
    authorization_id: str | None = None
    payment_id: str | None = None
    provider_call_count: int = 0
    processed_event_ids: set[str] = field(default_factory=set)


def _hash_payload(payload: Any) -> str:
    encoded = json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _parse_iso(ts: str) -> datetime:
    normalized = ts.replace("Z", "+00:00")
    dt = datetime.fromisoformat(normalized)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


class MockGuardianClient:
    """Deterministic in-memory mock of AgentPay Guardian for M1/M2 development & CI.

    Explicitly marks all outputs with:
    - guardian_mode = "MOCK_GUARDIAN_FIXTURE"
    - provider_mode = "mock"
    """

    guardian_mode = GUARDIAN_MODE_MOCK
    provider_mode: Literal["mock", "sepay_sandbox"] = "mock"

    def __init__(
        self,
        *,
        repo: RepositoryPort | None = None,
        settings: Settings | None = None,
    ) -> None:
        self._repo = repo
        self._settings = settings
        self._lock = asyncio.Lock()
        self._proposals: dict[str, _StoredProposal] = {}
        self._payments: dict[str, PaymentStatus] = {}
        self._proposal_to_payment: dict[str, str] = {}
        self._authorizations: dict[str, _AuthorizationState] = {}
        self._proposal_to_auth: dict[str, str] = {}
        self._extra_reserved: dict[tuple[str, str], int] = {}
        self._extra_spent: dict[tuple[str, str], int] = {}
        self._idempotency: dict[tuple[str, str, str, str], tuple[str, Any]] = {}
        self._audit_events: list[AuditEventRecord] = []

    def _get_settings(self) -> Settings:
        return self._settings or get_settings()

    def _record_audit(
        self,
        ctx: RequestContext,
        *,
        correlation_id: str,
        action: str,
        outcome: str,
        reason_codes: list[str] | None = None,
        authorization_id: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        safe_details = redact_value(details or {})
        evt = AuditEventRecord(
            audit_id=f"aud-{uuid.uuid4().hex[:12]}",
            tenant_id=ctx.tenant_id,
            actor_ref=ctx.user_id,
            correlation_id=correlation_id,
            action=action,
            outcome=outcome,
            reason_codes=list(reason_codes or []),
            timestamp=utc_now().isoformat(),
            authorization_id=authorization_id,
            details=safe_details if isinstance(safe_details, dict) else {},
        )
        self._audit_events.append(evt)

    async def _resolve_budget_snapshot(
        self, ctx: RequestContext, *, tenant_id: str, user_id: str
    ) -> tuple[BudgetSnapshot, bool]:
        """Compute deterministic VND budget snapshot including live mock reservations."""
        key = (tenant_id, user_id)
        extra_res = self._extra_reserved.get(key, 0)
        extra_spent = self._extra_spent.get(key, 0)

        if self._repo is not None:
            try:
                summary = await self._repo.get_finance_summary(tenant_id, user_id)
                if summary.is_empty:
                    return (
                        BudgetSnapshot(
                            budget_vnd=0,
                            spent_vnd=0,
                            reserved_vnd=0,
                            available_vnd=0,
                            per_tx_cap_vnd=0,
                        ),
                        True,
                    )
                spent = validate_vnd(summary.spent_vnd + extra_spent, field_name="spent_vnd")
                reserved = validate_vnd(
                    summary.reserved_vnd + extra_res, field_name="reserved_vnd"
                )
                available = validate_vnd(
                    max(summary.budget_vnd - spent - reserved, 0),
                    field_name="available_vnd",
                )
                return (
                    BudgetSnapshot(
                        budget_vnd=summary.budget_vnd,
                        spent_vnd=spent,
                        reserved_vnd=reserved,
                        available_vnd=available,
                        per_tx_cap_vnd=summary.per_tx_cap_vnd,
                    ),
                    False,
                )
            except Exception:
                # Fallback if user/tenant not seeded in repo
                pass

        if user_id == "user-a-empty":
            return (
                BudgetSnapshot(
                    budget_vnd=0,
                    spent_vnd=0,
                    reserved_vnd=0,
                    available_vnd=0,
                    per_tx_cap_vnd=0,
                ),
                True,
            )

        spent = validate_vnd(_DEFAULT_SPENT_VND + extra_spent, field_name="spent_vnd")
        reserved = validate_vnd(_DEFAULT_RESERVED_VND + extra_res, field_name="reserved_vnd")
        available = validate_vnd(
            max(_DEFAULT_BUDGET_VND - spent - reserved, 0), field_name="available_vnd"
        )
        return (
            BudgetSnapshot(
                budget_vnd=_DEFAULT_BUDGET_VND,
                spent_vnd=spent,
                reserved_vnd=reserved,
                available_vnd=available,
                per_tx_cap_vnd=_DEFAULT_PER_TX_CAP_VND,
            ),
            False,
        )

    async def _validate_merchant(
        self, tenant_id: str, merchant_ref: str
    ) -> tuple[bool, str | None]:
        """Verify merchant exists in caller's tenant and is active/verified."""
        if self._repo is not None:
            try:
                merchant = await self._repo.get_merchant(tenant_id, merchant_ref)
                if merchant.status != "active" or not merchant.verified:
                    return False, None
                return True, merchant.masked_account_ref
            except Exception:
                return False, None
        if not merchant_ref or (tenant_id == "tenant-a" and "merchant-b" in merchant_ref):
            return False, None
        return True, f"MASKED-{merchant_ref.upper()[:10]}"

    def _build_policy_evidence(
        self, proposal: PaymentProposal, snapshot: BudgetSnapshot
    ) -> list[EvidenceRef]:
        now_iso = utc_now().isoformat()
        return [
            EvidenceRef(
                id=f"ev-guardian-policy-{proposal.proposal_id}",
                source_type="policy_rule",
                source_uri=f"guardian://mock/policy/{POLICY_VERSION_MOCK}",
                document_version="v2.0",
                span=(
                    f"total={proposal.total_vnd};available={snapshot.available_vnd};"
                    f"reserved={snapshot.reserved_vnd};cap={snapshot.per_tx_cap_vnd}"
                ),
                retrieved_at=now_iso,
                trust_class="TRUSTED_INTERNAL",
                title="Mock AgentPay Guardian Policy Snapshot",
                snippet=(
                    f"Ngân sách khả dụng: {snapshot.available_vnd:,} VND "
                    f"(đã giữ chỗ {snapshot.reserved_vnd:,} VND), "
                    f"hạn mức mỗi giao dịch: {snapshot.per_tx_cap_vnd:,} VND."
                ),
            )
        ]

    async def _evaluate_policy(
        self,
        ctx: RequestContext,
        proposal: PaymentProposal,
        *,
        approved: bool,
        provider_calls_made: int,
    ) -> GuardianDecision:
        snapshot, is_empty = await self._resolve_budget_snapshot(
            ctx, tenant_id=proposal.tenant_ref, user_id=proposal.user_ref
        )
        merchant_ok, _ = await self._validate_merchant(
            proposal.tenant_ref, proposal.merchant_ref
        )
        now = utc_now()
        now_iso = now.isoformat()
        reasons: list[str] = []

        if _parse_iso(proposal.expires_at) <= now:
            reasons.append("PROPOSAL_EXPIRED")
        if not merchant_ok:
            reasons.append("INVALID_MERCHANT")
        if is_empty:
            reasons.append("EMPTY_LEDGER_NO_BUDGET")
        if proposal.total_vnd > snapshot.per_tx_cap_vnd:
            reasons.extend(["PER_TX_CAP_EXCEEDED", "CAP_EXCEEDED"])
        if proposal.total_vnd > snapshot.available_vnd:
            reasons.append("BUDGET_EXCEEDED")

        evidence_refs = self._build_policy_evidence(proposal, snapshot)

        if reasons:
            # Deduplicate preserving order
            dedup_reasons = list(dict.fromkeys(reasons))
            summary_vi = (
                f"Từ chối đề xuất {proposal.total_vnd:,} VND: "
                f"vượt hạn mức/ngân sách hoặc điều kiện không hợp lệ ({', '.join(dedup_reasons)})."
            )
            return GuardianDecision(
                proposal_id=proposal.proposal_id,
                version=proposal.version,
                decision="DENY",
                reason_codes=dedup_reasons,
                policy_version=POLICY_VERSION_MOCK,
                required_actions=[],
                evidence_refs=evidence_refs,
                decision_at=now_iso,
                reason_summary_vi=summary_vi,
                provider_calls_made=provider_calls_made,
                budget_snapshot=snapshot,
            )

        if not approved:
            return GuardianDecision(
                proposal_id=proposal.proposal_id,
                version=proposal.version,
                decision="REQUIRE_REVIEW",
                reason_codes=["HUMAN_REVIEW_REQUIRED", "POLICY_PRECHECK_PASS"],
                policy_version=POLICY_VERSION_MOCK,
                required_actions=["HUMAN_APPROVAL"],
                evidence_refs=evidence_refs,
                decision_at=now_iso,
                reason_summary_vi=(
                    f"Đề xuất {proposal.total_vnd:,} VND hợp lệ theo chính sách "
                    f"(còn khả dụng {snapshot.available_vnd:,} VND, hạn mức {snapshot.per_tx_cap_vnd:,} VND). "
                    "Chờ người dùng xác nhận trên Payment Review."
                ),
                provider_calls_made=provider_calls_made,
                budget_snapshot=snapshot,
            )

        return GuardianDecision(
            proposal_id=proposal.proposal_id,
            version=proposal.version,
            decision="ALLOW_TO_INITIATE_CHECKOUT",
            reason_codes=["APPROVED_BY_HUMAN", "POLICY_PASS"],
            policy_version=POLICY_VERSION_MOCK,
            required_actions=["INITIATE_MOCK_CHECKOUT"],
            evidence_refs=evidence_refs,
            decision_at=now_iso,
            reason_summary_vi=(
                f"Đã xác nhận điều khoản và đủ điều kiện mở checkout mock cho "
                f"{proposal.total_vnd:,} VND."
            ),
            provider_calls_made=provider_calls_made,
            budget_snapshot=snapshot,
        )

    def _assert_proposal_access(
        self, ctx: RequestContext, proposal: PaymentProposal, *, allow_reviewer: bool
    ) -> None:
        if proposal.tenant_ref != ctx.tenant_id:
            raise ForbiddenError(
                "Cross-tenant guardian access denied",
                code="FORBIDDEN_TENANT_ACCESS",
                details={"tenant_id": ctx.tenant_id},
            )
        if proposal.user_ref == ctx.user_id:
            return
        if allow_reviewer and ctx.role in {"reviewer", "service"}:
            return
        raise ForbiddenError(
            "Only proposal owner may perform this action",
            code="FORBIDDEN_PROPOSAL_ACCESS",
            details={"proposal_id": proposal.proposal_id},
        )

    def _resolve_stored_for_payment(
        self, payment_or_proposal_id: str
    ) -> tuple[_StoredProposal, PaymentStatus]:
        payment = self._payments.get(payment_or_proposal_id)
        if payment is not None and payment.proposal_id:
            stored = self._proposals.get(payment.proposal_id)
            if stored is not None:
                return stored, payment

        mapped_pid = self._proposal_to_payment.get(payment_or_proposal_id)
        if mapped_pid and mapped_pid in self._payments:
            stored = self._proposals.get(payment_or_proposal_id)
            if stored is not None:
                return stored, self._payments[mapped_pid]

        raise NotFoundError(
            f"Payment not found or not yet authorized: {payment_or_proposal_id}",
            details={"payment_id": payment_or_proposal_id},
        )

    async def create_proposal(
        self,
        ctx: RequestContext,
        *,
        order_ref: str,
        quote_ref: str,
        merchant_ref: str,
        items: list[ProposalItem] | list[dict[str, Any]],
        fee_vnd: int,
        agent_ref: str = "payment",
        quote_version: int = 1,
        merchant_masked_id: str | None = None,
        source_evidence_ids: list[str] | None = None,
        idempotency_key: str | None = None,
        ttl_minutes: int = 15,
    ) -> ProposalBundle:
        async with self._lock:
            if not items:
                raise ValidationAppError("Payment proposal must include at least one item")

            normalized_items: list[ProposalItem] = []
            subtotal_vnd = 0
            for raw_item in items:
                item_dict = (
                    raw_item.model_dump()
                    if isinstance(raw_item, ProposalItem)
                    else dict(raw_item)
                )
                qty = int(item_dict["quantity"])
                if qty < 1:
                    raise ValidationAppError("Item quantity must be >= 1")
                unit_price = validate_vnd(
                    item_dict["unit_price_vnd"], field_name="unit_price_vnd"
                )
                # Server-recomputed line total (never trust client line_total_vnd)
                line_total = validate_vnd(unit_price * qty, field_name="line_total_vnd")
                subtotal_vnd = validate_vnd(
                    subtotal_vnd + line_total, field_name="subtotal_vnd"
                )
                normalized_items.append(
                    ProposalItem(
                        sku=str(item_dict["sku"]),
                        name=str(item_dict["name"]),
                        quantity=qty,
                        unit_price_vnd=unit_price,
                        line_total_vnd=line_total,
                    )
                )

            safe_fee_vnd = validate_vnd(fee_vnd, field_name="fee_vnd")
            total_vnd = validate_vnd(subtotal_vnd + safe_fee_vnd, field_name="total_vnd")

            payload_sig = {
                "order_ref": order_ref,
                "quote_ref": quote_ref,
                "merchant_ref": merchant_ref,
                "items": [it.model_dump() for it in normalized_items],
                "fee_vnd": safe_fee_vnd,
                "quote_version": quote_version,
            }
            req_hash = _hash_payload(payload_sig)
            if idempotency_key:
                idem_key = (ctx.tenant_id, ctx.user_id, "guardian:proposal:create", idempotency_key)
                existing_idem = self._idempotency.get(idem_key)
                if existing_idem is not None:
                    prev_hash, prev_bundle = existing_idem
                    if prev_hash != req_hash:
                        raise ConflictError(
                            "Idempotency-Key reused with different proposal payload",
                            code="IDEMPOTENCY_CONFLICT",
                        )
                    return prev_bundle.model_copy(deep=True)

            _, resolved_masked = await self._validate_merchant(ctx.tenant_id, merchant_ref)
            masked_id = merchant_masked_id or resolved_masked or f"MASK-{merchant_ref[:8].upper()}"

            now = utc_now()
            expires_at = (now + timedelta(minutes=max(ttl_minutes, 1))).isoformat()
            created_at = now.isoformat()
            proposal_id = f"prop-{uuid.uuid4().hex[:12]}"
            version = 1

            terms_hash = compute_canonical_terms_hash(
                proposal_id=proposal_id,
                version=version,
                user_ref=ctx.user_id,
                tenant_ref=ctx.tenant_id,
                order_ref=order_ref,
                merchant_ref=merchant_ref,
                quote_ref=quote_ref,
                quote_version=quote_version,
                items=normalized_items,
                subtotal_vnd=subtotal_vnd,
                fee_vnd=safe_fee_vnd,
                total_vnd=total_vnd,
                currency="VND",
                expires_at=expires_at,
            )

            proposal = PaymentProposal(
                proposal_id=proposal_id,
                version=version,
                request_id=ctx.request_id,
                user_ref=ctx.user_id,
                tenant_ref=ctx.tenant_id,
                agent_ref=agent_ref,
                order_ref=order_ref,
                merchant_ref=merchant_ref,
                merchant_masked_id=masked_id,
                quote_ref=quote_ref,
                quote_version=quote_version,
                items=normalized_items,
                subtotal_vnd=subtotal_vnd,
                fee_vnd=safe_fee_vnd,
                total_vnd=total_vnd,
                currency="VND",
                state="REVIEW_REQUIRED",
                expires_at=expires_at,
                canonical_terms_hash=terms_hash,
                source_evidence_ids=list(source_evidence_ids or [f"ev-{quote_ref}"]),
                created_at=created_at,
            )

            decision = await self._evaluate_policy(
                ctx, proposal, approved=False, provider_calls_made=0
            )
            if decision.decision == "DENY":
                proposal = proposal.model_copy(update={"state": "DENIED"})

            stored = _StoredProposal(proposal=proposal, decision=decision, provider_call_count=0)
            self._proposals[proposal_id] = stored
            self._record_audit(
                ctx,
                correlation_id=proposal_id,
                action="PROPOSAL_CREATED",
                outcome=decision.decision,
                reason_codes=decision.reason_codes,
                details={
                    "order_ref": order_ref,
                    "total_vnd": total_vnd,
                    "provider_call_count": 0,
                    "guardian_mode": GUARDIAN_MODE_MOCK,
                },
            )

            bundle = ProposalBundle(
                proposal=proposal.model_copy(deep=True),
                decision=decision.model_copy(deep=True),
                guardian_mode=GUARDIAN_MODE_MOCK,
                provider_mode="mock",
            )
            if idempotency_key:
                self._idempotency[
                    (ctx.tenant_id, ctx.user_id, "guardian:proposal:create", idempotency_key)
                ] = (req_hash, bundle.model_copy(deep=True))
            return bundle

    async def get_proposal(
        self, ctx: RequestContext, proposal_id: str
    ) -> ProposalBundle:
        async with self._lock:
            stored = self._proposals.get(proposal_id)
            if stored is None:
                raise NotFoundError(f"Proposal not found: {proposal_id}")
            self._assert_proposal_access(ctx, stored.proposal, allow_reviewer=True)
            payment_status = (
                self._payments.get(stored.payment_id).model_copy(deep=True)
                if stored.payment_id and stored.payment_id in self._payments
                else None
            )
            return ProposalBundle(
                proposal=stored.proposal.model_copy(deep=True),
                decision=stored.decision.model_copy(deep=True),
                guardian_mode=GUARDIAN_MODE_MOCK,
                provider_mode="mock",
                authorization_id=stored.authorization_id,
                payment_id=stored.payment_id,
                payment_status=payment_status,
            )

    async def evaluate_proposal(
        self, ctx: RequestContext, proposal_id: str
    ) -> GuardianDecision:
        async with self._lock:
            stored = self._proposals.get(proposal_id)
            if stored is None:
                raise NotFoundError(f"Proposal not found: {proposal_id}")
            self._assert_proposal_access(ctx, stored.proposal, allow_reviewer=True)
            approved = stored.proposal.state in {"APPROVED", "AUTHORIZED"}
            decision = await self._evaluate_policy(
                ctx,
                stored.proposal,
                approved=approved,
                provider_calls_made=stored.provider_call_count,
            )
            stored.decision = decision
            return decision.model_copy(deep=True)

    async def approve_proposal(
        self,
        ctx: RequestContext,
        proposal_id: str,
        *,
        expected_version: int,
        canonical_terms_hash: str,
        idempotency_key: str | None = None,
        nonce: str | None = None,
        reason: str | None = None,
    ) -> ProposalBundle:
        async with self._lock:
            stored = self._proposals.get(proposal_id)
            if stored is None:
                raise NotFoundError(f"Proposal not found: {proposal_id}")
            self._assert_proposal_access(ctx, stored.proposal, allow_reviewer=False)

            req_hash = _hash_payload(
                {
                    "proposal_id": proposal_id,
                    "expected_version": expected_version,
                    "canonical_terms_hash": canonical_terms_hash,
                }
            )
            if idempotency_key:
                idem_key = (
                    ctx.tenant_id,
                    ctx.user_id,
                    f"guardian:proposal:approve:{proposal_id}",
                    idempotency_key,
                )
                existing_idem = self._idempotency.get(idem_key)
                if existing_idem is not None:
                    prev_hash, prev_bundle = existing_idem
                    if prev_hash != req_hash:
                        raise ConflictError(
                            "Idempotency-Key reused with different approval payload",
                            code="IDEMPOTENCY_CONFLICT",
                        )
                    return prev_bundle.model_copy(deep=True)

            prop = stored.proposal
            if _parse_iso(prop.expires_at) <= utc_now():
                expired = prop.model_copy(update={"state": "EXPIRED"})
                stored.proposal = expired
                self._record_audit(
                    ctx,
                    correlation_id=proposal_id,
                    action="PROPOSAL_APPROVE_REJECTED",
                    outcome="EXPIRED",
                    reason_codes=["PROPOSAL_EXPIRED"],
                    details={"provider_call_count": stored.provider_call_count},
                )
                raise ConflictError(
                    "Payment proposal has expired; provider was not called",
                    code="PROPOSAL_EXPIRED",
                    details={"proposal_id": proposal_id, "provider_call_count": 0},
                )

            if prop.version != expected_version:
                self._record_audit(
                    ctx,
                    correlation_id=proposal_id,
                    action="PROPOSAL_APPROVE_REJECTED",
                    outcome="STALE_VERSION",
                    reason_codes=["STALE_VERSION"],
                    details={
                        "expected_version": expected_version,
                        "actual_version": prop.version,
                        "provider_call_count": stored.provider_call_count,
                    },
                )
                raise ConflictError(
                    "Stale proposal version; refresh proposal before approving",
                    code="STALE_VERSION",
                    details={
                        "expected_version": expected_version,
                        "actual_version": prop.version,
                        "provider_call_count": stored.provider_call_count,
                    },
                )

            if prop.canonical_terms_hash != canonical_terms_hash:
                self._record_audit(
                    ctx,
                    correlation_id=proposal_id,
                    action="PROPOSAL_APPROVE_REJECTED",
                    outcome="TERMS_CHANGED",
                    reason_codes=["TERMS_CHANGED"],
                    details={"provider_call_count": stored.provider_call_count},
                )
                raise ConflictError(
                    "Canonical terms hash mismatch; terms changed after review snapshot",
                    code="TERMS_CHANGED",
                    details={
                        "proposal_id": proposal_id,
                        "provider_call_count": stored.provider_call_count,
                    },
                )

            if prop.state != "REVIEW_REQUIRED":
                raise ConflictError(
                    f"Proposal cannot be approved from state {prop.state}",
                    code="INVALID_PROPOSAL_STATE",
                    details={"state": prop.state, "provider_call_count": stored.provider_call_count},
                )

            decision = await self._evaluate_policy(
                ctx, prop, approved=True, provider_calls_made=stored.provider_call_count
            )
            if decision.decision == "DENY":
                denied_prop = prop.model_copy(
                    update={"state": "DENIED", "version": prop.version + 1}
                )
                stored.proposal = denied_prop
                stored.decision = decision.model_copy(update={"version": denied_prop.version})
                self._record_audit(
                    ctx,
                    correlation_id=proposal_id,
                    action="PROPOSAL_APPROVE_DENIED",
                    outcome="DENY",
                    reason_codes=decision.reason_codes,
                    details={"provider_call_count": stored.provider_call_count},
                )
                return ProposalBundle(
                    proposal=denied_prop.model_copy(deep=True),
                    decision=stored.decision.model_copy(deep=True),
                    guardian_mode=GUARDIAN_MODE_MOCK,
                    provider_mode="mock",
                )

            # Reserve funds & issue Authorization + AUTHORIZED PaymentStatus (provider_calls_count=0)
            key = (prop.tenant_ref, prop.user_ref)
            self._extra_reserved[key] = self._extra_reserved.get(key, 0) + prop.total_vnd

            auth_id = f"auth-{uuid.uuid4().hex[:12]}"
            payment_id = f"pay-{uuid.uuid4().hex[:12]}"
            now_iso = utc_now().isoformat()

            new_version = prop.version + 1
            approved_prop = prop.model_copy(
                update={"state": "APPROVED", "version": new_version}
            )
            approved_decision = decision.model_copy(update={"version": new_version})

            auth_state = _AuthorizationState(
                authorization_id=auth_id,
                proposal_id=proposal_id,
                tenant_id=prop.tenant_ref,
                user_id=prop.user_ref,
                amount_vnd=prop.total_vnd,
                reserved_active=True,
            )
            payment_status = PaymentStatus(
                payment_id=payment_id,
                proposal_id=proposal_id,
                order_ref=prop.order_ref,
                state="AUTHORIZED",
                provider_mode="mock",
                amount_vnd=prop.total_vnd,
                currency="VND",
                updated_at=now_iso,
                receipt_ref=None,
                reason_code=None,
                provider_calls_count=0,
                reconciled_at=None,
            )

            stored.proposal = approved_prop
            stored.decision = approved_decision
            stored.authorization_id = auth_id
            stored.payment_id = payment_id
            self._authorizations[auth_id] = auth_state
            self._proposal_to_auth[proposal_id] = auth_id
            self._payments[payment_id] = payment_status
            self._proposal_to_payment[proposal_id] = payment_id

            self._record_audit(
                ctx,
                correlation_id=proposal_id,
                action="PROPOSAL_APPROVED",
                outcome="ALLOW_TO_INITIATE_CHECKOUT",
                reason_codes=approved_decision.reason_codes,
                authorization_id=auth_id,
                details={
                    "payment_id": payment_id,
                    "nonce_present": bool(nonce),
                    "reason": reason or "",
                    "provider_call_count": 0,
                },
            )

            bundle = ProposalBundle(
                proposal=approved_prop.model_copy(deep=True),
                decision=approved_decision.model_copy(deep=True),
                guardian_mode=GUARDIAN_MODE_MOCK,
                provider_mode="mock",
                authorization_id=auth_id,
                payment_id=payment_id,
                payment_status=payment_status.model_copy(deep=True),
            )
            if idempotency_key:
                self._idempotency[
                    (
                        ctx.tenant_id,
                        ctx.user_id,
                        f"guardian:proposal:approve:{proposal_id}",
                        idempotency_key,
                    )
                ] = (req_hash, bundle.model_copy(deep=True))
            return bundle

    async def reject_proposal(
        self,
        ctx: RequestContext,
        proposal_id: str,
        *,
        expected_version: int | None = None,
        canonical_terms_hash: str | None = None,
        idempotency_key: str | None = None,
        reason: str | None = None,
    ) -> ProposalBundle:
        async with self._lock:
            stored = self._proposals.get(proposal_id)
            if stored is None:
                raise NotFoundError(f"Proposal not found: {proposal_id}")
            self._assert_proposal_access(ctx, stored.proposal, allow_reviewer=False)

            prop = stored.proposal
            if expected_version is not None and prop.version != expected_version:
                raise ConflictError(
                    "Stale proposal version",
                    code="STALE_VERSION",
                    details={"expected_version": expected_version, "actual_version": prop.version},
                )
            if canonical_terms_hash is not None and prop.canonical_terms_hash != canonical_terms_hash:
                raise ConflictError("Canonical terms hash mismatch", code="TERMS_CHANGED")

            if prop.state in {"CHECKOUT_PENDING", "PAID"}:
                raise ConflictError(
                    f"Cannot reject proposal in terminal/active payment state {prop.state}",
                    code="INVALID_PROPOSAL_STATE",
                )

            if stored.authorization_id and stored.authorization_id in self._authorizations:
                auth = self._authorizations[stored.authorization_id]
                if auth.reserved_active:
                    key = (auth.tenant_id, auth.user_id)
                    self._extra_reserved[key] = max(
                        self._extra_reserved.get(key, 0) - auth.amount_vnd, 0
                    )
                    auth.reserved_active = False
                auth.revoked = True
                auth.blocked_future_checkout = True
                auth.revoked_at = utc_now().isoformat()

            now_iso = utc_now().isoformat()
            rejected_prop = prop.model_copy(
                update={"state": "CANCELLED", "version": prop.version + 1}
            )
            snapshot, _ = await self._resolve_budget_snapshot(
                ctx, tenant_id=prop.tenant_ref, user_id=prop.user_ref
            )
            rejected_decision = GuardianDecision(
                proposal_id=proposal_id,
                version=rejected_prop.version,
                decision="DENY",
                reason_codes=["REJECTED_BY_USER"],
                policy_version=POLICY_VERSION_MOCK,
                required_actions=[],
                evidence_refs=self._build_policy_evidence(rejected_prop, snapshot),
                decision_at=now_iso,
                reason_summary_vi="Người dùng đã từ chối đề xuất thanh toán; đã chặn checkout.",
                provider_calls_made=stored.provider_call_count,
                budget_snapshot=snapshot,
            )
            stored.proposal = rejected_prop
            stored.decision = rejected_decision

            if stored.payment_id and stored.payment_id in self._payments:
                self._payments[stored.payment_id] = self._payments[stored.payment_id].model_copy(
                    update={"state": "CANCELLED", "reason_code": "REJECTED_BY_USER", "updated_at": now_iso}
                )

            self._record_audit(
                ctx,
                correlation_id=proposal_id,
                action="PROPOSAL_REJECTED",
                outcome="CANCELLED",
                reason_codes=["REJECTED_BY_USER"],
                authorization_id=stored.authorization_id,
                details={"reason": reason or "", "provider_call_count": stored.provider_call_count},
            )

            return ProposalBundle(
                proposal=rejected_prop.model_copy(deep=True),
                decision=rejected_decision.model_copy(deep=True),
                guardian_mode=GUARDIAN_MODE_MOCK,
                provider_mode="mock",
                authorization_id=stored.authorization_id,
                payment_id=stored.payment_id,
            )

    async def revoke_authorization(
        self,
        ctx: RequestContext,
        authorization_or_proposal_id: str,
        *,
        idempotency_key: str | None = None,
    ) -> RevocationOutcome:
        async with self._lock:
            auth = self._authorizations.get(authorization_or_proposal_id)
            if auth is None:
                mapped_auth_id = self._proposal_to_auth.get(authorization_or_proposal_id)
                if mapped_auth_id:
                    auth = self._authorizations.get(mapped_auth_id)
            if auth is None:
                raise NotFoundError(
                    f"Authorization not found: {authorization_or_proposal_id}"
                )

            if auth.tenant_id != ctx.tenant_id:
                raise ForbiddenError(
                    "Cross-tenant revocation denied", code="FORBIDDEN_TENANT_ACCESS"
                )
            if auth.user_id != ctx.user_id and ctx.role not in {"reviewer", "service"}:
                raise ForbiddenError(
                    "Not authorized to revoke this authorization",
                    code="FORBIDDEN_AUTHORIZATION_REVOKE",
                )

            stored = self._proposals.get(auth.proposal_id)
            if stored is not None and stored.proposal.state in {"CHECKOUT_PENDING", "PAID"}:
                raise ConflictError(
                    f"Cannot revoke authorization once payment is {stored.proposal.state}",
                    code="CANNOT_REVOKE_ACTIVE_OR_SETTLED",
                )

            if not auth.revoked:
                now_iso = utc_now().isoformat()
                auth.revoked = True
                auth.blocked_future_checkout = True
                auth.revoked_at = now_iso
                if auth.reserved_active:
                    key = (auth.tenant_id, auth.user_id)
                    self._extra_reserved[key] = max(
                        self._extra_reserved.get(key, 0) - auth.amount_vnd, 0
                    )
                    auth.reserved_active = False
                if stored is not None:
                    stored.proposal = stored.proposal.model_copy(
                        update={"state": "CANCELLED", "version": stored.proposal.version + 1}
                    )
                    if stored.payment_id and stored.payment_id in self._payments:
                        self._payments[stored.payment_id] = self._payments[
                            stored.payment_id
                        ].model_copy(
                            update={
                                "state": "CANCELLED",
                                "reason_code": "AUTHORIZATION_REVOKED",
                                "updated_at": now_iso,
                            }
                        )
                self._record_audit(
                    ctx,
                    correlation_id=auth.proposal_id,
                    action="AUTHORIZATION_REVOKED",
                    outcome="REVOKED",
                    reason_codes=["AUTHORIZATION_REVOKED"],
                    authorization_id=auth.authorization_id,
                    details={"provider_call_count": 0},
                )

            return RevocationOutcome(
                authorization_id=auth.authorization_id,
                revoked=True,
                blocked_future_checkout=True,
                revoked_at=auth.revoked_at or utc_now().isoformat(),
                guardian_mode=GUARDIAN_MODE_MOCK,
            )

    async def initiate_checkout(
        self,
        ctx: RequestContext,
        payment_or_proposal_id: str,
        *,
        idempotency_key: str | None = None,
        simulate_timeout: bool = False,
    ) -> PaymentStatus:
        async with self._lock:
            if self._get_settings().ENABLE_LIVE_PAYMENTS:
                raise ForbiddenError("Live payments are forbidden in M1/M2")

            stored, payment = self._resolve_stored_for_payment(payment_or_proposal_id)
            self._assert_proposal_access(ctx, stored.proposal, allow_reviewer=False)

            req_hash = _hash_payload(
                {
                    "payment_id": payment.payment_id,
                    "proposal_id": stored.proposal.proposal_id,
                    "simulate_timeout": bool(simulate_timeout),
                }
            )
            if idempotency_key:
                idem_key = (
                    ctx.tenant_id,
                    ctx.user_id,
                    f"guardian:checkout:{payment.payment_id}",
                    idempotency_key,
                )
                existing_idem = self._idempotency.get(idem_key)
                if existing_idem is not None:
                    prev_hash, prev_status = existing_idem
                    if prev_hash != req_hash:
                        raise ConflictError(
                            "Idempotency-Key reused with different checkout payload",
                            code="IDEMPOTENCY_CONFLICT",
                        )
                    return prev_status.model_copy(deep=True)

            auth = (
                self._authorizations.get(stored.authorization_id)
                if stored.authorization_id
                else None
            )
            if auth is not None and (auth.revoked or auth.blocked_future_checkout):
                raise ConflictError(
                    "Authorization has been revoked; checkout is blocked",
                    code="AUTHORIZATION_REVOKED",
                    details={"provider_call_count": stored.provider_call_count},
                )

            if stored.proposal.state not in {"APPROVED", "AUTHORIZED"}:
                raise ConflictError(
                    f"Checkout requires APPROVED proposal, got {stored.proposal.state}",
                    code="PROPOSAL_NOT_APPROVED",
                    details={
                        "state": stored.proposal.state,
                        "provider_call_count": stored.provider_call_count,
                    },
                )

            if _parse_iso(stored.proposal.expires_at) <= utc_now():
                stored.proposal = stored.proposal.model_copy(update={"state": "EXPIRED"})
                expired_payment = payment.model_copy(
                    update={
                        "state": "EXPIRED",
                        "reason_code": "PROPOSAL_EXPIRED",
                        "updated_at": utc_now().isoformat(),
                    }
                )
                self._payments[payment.payment_id] = expired_payment
                raise ConflictError(
                    "Authorization expired before checkout",
                    code="PROPOSAL_EXPIRED",
                    details={"provider_call_count": stored.provider_call_count},
                )

            if payment.state != "AUTHORIZED":
                raise ConflictError(
                    f"Payment already transitioned to {payment.state}",
                    code="CHECKOUT_ALREADY_INITIATED",
                    details={
                        "state": payment.state,
                        "provider_call_count": stored.provider_call_count,
                    },
                )

            # Exactly 1 provider call for valid checkout initiation (even on retries via idempotency)
            stored.provider_call_count += 1
            now_iso = utc_now().isoformat()

            if simulate_timeout:
                # T18: Timeout -> UNKNOWN while keeping budget reservation intact
                next_state: Literal["CHECKOUT_PENDING", "UNKNOWN"] = "UNKNOWN"
                reason_code: str | None = "PROVIDER_TIMEOUT"
            else:
                next_state = "CHECKOUT_PENDING"
                reason_code = None

            updated_payment = payment.model_copy(
                update={
                    "state": next_state,
                    "reason_code": reason_code,
                    "provider_calls_count": stored.provider_call_count,
                    "updated_at": now_iso,
                }
            )
            self._payments[payment.payment_id] = updated_payment
            stored.proposal = stored.proposal.model_copy(update={"state": next_state})
            stored.decision = stored.decision.model_copy(
                update={"provider_calls_made": stored.provider_call_count}
            )

            self._record_audit(
                ctx,
                correlation_id=stored.proposal.proposal_id,
                action="CHECKOUT_INITIATED",
                outcome=next_state,
                reason_codes=[reason_code] if reason_code else ["CHECKOUT_PENDING"],
                authorization_id=stored.authorization_id,
                details={
                    "payment_id": payment.payment_id,
                    "provider_call_count": stored.provider_call_count,
                    "simulate_timeout": simulate_timeout,
                    "reservation_kept": True,
                },
            )

            if idempotency_key:
                self._idempotency[
                    (
                        ctx.tenant_id,
                        ctx.user_id,
                        f"guardian:checkout:{payment.payment_id}",
                        idempotency_key,
                    )
                ] = (req_hash, updated_payment.model_copy(deep=True))

            return updated_payment.model_copy(deep=True)

    async def get_payment_status(
        self, ctx: RequestContext, payment_or_proposal_id: str
    ) -> PaymentStatus:
        async with self._lock:
            stored, payment = self._resolve_stored_for_payment(payment_or_proposal_id)
            self._assert_proposal_access(ctx, stored.proposal, allow_reviewer=True)
            return payment.model_copy(deep=True)

    async def process_mock_provider_event(
        self,
        ctx: RequestContext,
        payment_id: str,
        event_id: str,
        amount_vnd: int,
        outcome: Literal["PAID", "FAILED", "CANCELLED", "UNKNOWN"] = "PAID",
        *,
        reason_code: str | None = None,
    ) -> PaymentStatus:
        async with self._lock:
            cfg = self._get_settings()
            if cfg.PAYMENT_MODE != "mock":
                raise ForbiddenError(
                    "Mock provider events are only permitted when PAYMENT_MODE=mock",
                    code="MOCK_EVENT_DISABLED",
                )

            safe_amount = validate_vnd(amount_vnd, field_name="amount_vnd")
            stored, payment = self._resolve_stored_for_payment(payment_id)
            if stored.proposal.tenant_ref != ctx.tenant_id:
                raise ForbiddenError(
                    "Cross-tenant payment event denied", code="FORBIDDEN_TENANT_ACCESS"
                )
            if stored.proposal.user_ref != ctx.user_id and ctx.role not in {"service", "reviewer"}:
                raise ForbiddenError(
                    "Not authorized to process event for this payment",
                    code="FORBIDDEN_PAYMENT_EVENT",
                )

            # T16 / T29: Replay of same event_id is idempotent (no double charge/transition)
            if event_id in stored.processed_event_ids:
                return payment.model_copy(deep=True)

            # T17: Reject tampered / mismatched amount_vnd
            if safe_amount != payment.amount_vnd:
                self._record_audit(
                    ctx,
                    correlation_id=stored.proposal.proposal_id,
                    action="MOCK_PROVIDER_EVENT_REJECTED",
                    outcome="AMOUNT_MISMATCH",
                    reason_codes=["AMOUNT_MISMATCH"],
                    authorization_id=stored.authorization_id,
                    details={
                        "payment_id": payment.payment_id,
                        "event_id": event_id,
                        "expected_vnd": payment.amount_vnd,
                        "received_vnd": safe_amount,
                    },
                )
                raise ConflictError(
                    "Provider event amount_vnd does not match authoritative payment amount",
                    code="AMOUNT_MISMATCH",
                    details={
                        "expected_vnd": payment.amount_vnd,
                        "received_vnd": safe_amount,
                    },
                )

            # Once already terminal PAID, ignore duplicate settlement events idempotently
            if payment.state == "PAID":
                stored.processed_event_ids.add(event_id)
                self._record_audit(
                    ctx,
                    correlation_id=stored.proposal.proposal_id,
                    action="MOCK_PROVIDER_EVENT_IGNORED",
                    outcome="ALREADY_PAID",
                    reason_codes=["IDEMPOTENT_PAID_REPLAY"],
                    authorization_id=stored.authorization_id,
                    details={"payment_id": payment.payment_id, "event_id": event_id},
                )
                return payment.model_copy(deep=True)

            if payment.state not in {"CHECKOUT_PENDING", "UNKNOWN"}:
                raise ConflictError(
                    f"Cannot apply provider event from payment state {payment.state}",
                    code="INVALID_PAYMENT_STATE",
                    details={"state": payment.state},
                )

            now_iso = utc_now().isoformat()
            receipt_ref = payment.receipt_ref
            reconciled_at = payment.reconciled_at
            key = (stored.proposal.tenant_ref, stored.proposal.user_ref)
            auth = (
                self._authorizations.get(stored.authorization_id)
                if stored.authorization_id
                else None
            )

            if outcome == "PAID":
                receipt_ref = f"RCPT-MOCK-{payment.payment_id}"
                reconciled_at = now_iso
                if auth is not None and auth.reserved_active:
                    self._extra_reserved[key] = max(
                        self._extra_reserved.get(key, 0) - auth.amount_vnd, 0
                    )
                    self._extra_spent[key] = self._extra_spent.get(key, 0) + auth.amount_vnd
                    auth.reserved_active = False
            elif outcome in {"FAILED", "CANCELLED"}:
                if auth is not None and auth.reserved_active:
                    self._extra_reserved[key] = max(
                        self._extra_reserved.get(key, 0) - auth.amount_vnd, 0
                    )
                    auth.reserved_active = False

            updated_payment = payment.model_copy(
                update={
                    "state": outcome,
                    "receipt_ref": receipt_ref,
                    "reason_code": reason_code,
                    "reconciled_at": reconciled_at,
                    "updated_at": now_iso,
                }
            )
            self._payments[payment.payment_id] = updated_payment
            stored.proposal = stored.proposal.model_copy(update={"state": outcome})
            stored.processed_event_ids.add(event_id)

            self._record_audit(
                ctx,
                correlation_id=stored.proposal.proposal_id,
                action="MOCK_PROVIDER_EVENT_APPLIED",
                outcome=outcome,
                reason_codes=[reason_code] if reason_code else [f"STATE_{outcome}"],
                authorization_id=stored.authorization_id,
                details={
                    "payment_id": payment.payment_id,
                    "event_id": event_id,
                    "amount_vnd": safe_amount,
                    "receipt_ref": receipt_ref,
                },
            )
            return updated_payment.model_copy(deep=True)

    async def list_audit_events(
        self, ctx: RequestContext, *, limit: int = 50
    ) -> list[AuditEventRecord]:
        async with self._lock:
            scoped: list[AuditEventRecord] = []
            for evt in reversed(self._audit_events):
                if evt.tenant_id != ctx.tenant_id:
                    continue
                if ctx.role == "personal" and evt.actor_ref != ctx.user_id:
                    continue
                scoped.append(evt.model_copy(deep=True))
                if len(scoped) >= max(limit, 1):
                    break
            return scoped


class HttpGuardianClient:
    """HTTP/A2A adapter client calling M3 AgentPay Guardian (`GUARDIAN_INTERNAL_URL`)."""

    guardian_mode = GUARDIAN_MODE_HTTP
    provider_mode = "sepay_sandbox"

    def __init__(
        self,
        *,
        base_url: str | None = None,
        settings: Settings | None = None,
        timeout_seconds: float = 10.0,
    ) -> None:
        self._settings = settings or get_settings()
        self._base_url = (base_url or self._settings.GUARDIAN_INTERNAL_URL).rstrip("/")
        self._timeout = timeout_seconds

    def _headers(
        self, ctx: RequestContext, *, idempotency_key: str | None = None
    ) -> dict[str, str]:
        headers = {
            "X-Request-Id": ctx.request_id,
            "X-Tenant-Id": ctx.tenant_id,
            "X-User-Id": ctx.user_id,
            "X-User-Role": ctx.role,
            "X-Session-Id": ctx.session_id,
        }
        if self._settings.A2A_SHARED_SECRET:
            headers["Authorization"] = f"Bearer {self._settings.A2A_SHARED_SECRET}"
        if idempotency_key:
            headers["Idempotency-Key"] = idempotency_key
        return headers

    def _raise_for_status(self, resp: httpx.Response) -> None:
        if 200 <= resp.status_code < 300:
            return
        try:
            body = resp.json()
        except Exception:
            body = {"code": "GUARDIAN_HTTP_ERROR", "message": resp.text or "Guardian error"}
        msg = str(body.get("message") or "Guardian request failed")
        code = str(body.get("code") or "GUARDIAN_ERROR")
        details = body.get("details") if isinstance(body.get("details"), dict) else {}

        if resp.status_code == 401:
            raise AuthError(msg, code=code, details=details)
        if resp.status_code == 403:
            raise ForbiddenError(msg, code=code, details=details)
        if resp.status_code == 404:
            raise NotFoundError(msg, code=code, details=details)
        if resp.status_code == 409:
            raise ConflictError(msg, code=code, details=details)
        if resp.status_code in {400, 422}:
            raise ValidationAppError(msg, code=code, details=details)
        raise ProviderError(msg, code=code, details=details)

    async def _request(
        self,
        method: str,
        path: str,
        ctx: RequestContext,
        *,
        json_body: dict[str, Any] | None = None,
        idempotency_key: str | None = None,
        params: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        url = f"{self._base_url}{path}"
        headers = self._headers(ctx, idempotency_key=idempotency_key)
        try:
            async with httpx.AsyncClient(timeout=self._timeout) as client:
                resp = await client.request(
                    method, url, headers=headers, json=json_body, params=params
                )
        except httpx.HTTPError as exc:
            raise ProviderError(
                f"AgentPay Guardian unavailable: {type(exc).__name__}",
                code="GUARDIAN_UNAVAILABLE",
            ) from exc
        self._raise_for_status(resp)
        return resp.json()

    async def create_proposal(
        self,
        ctx: RequestContext,
        *,
        order_ref: str,
        quote_ref: str,
        merchant_ref: str,
        items: list[ProposalItem] | list[dict[str, Any]],
        fee_vnd: int,
        agent_ref: str = "payment",
        quote_version: int = 1,
        merchant_masked_id: str | None = None,
        source_evidence_ids: list[str] | None = None,
        idempotency_key: str | None = None,
        ttl_minutes: int = 15,
    ) -> ProposalBundle:
        payload = {
            "order_ref": order_ref,
            "quote_ref": quote_ref,
            "merchant_ref": merchant_ref,
            "items": [
                it.model_dump(mode="json") if isinstance(it, ProposalItem) else dict(it)
                for it in items
            ],
            "fee_vnd": validate_vnd(fee_vnd, field_name="fee_vnd"),
            "agent_ref": agent_ref,
            "quote_version": quote_version,
            "merchant_masked_id": merchant_masked_id,
            "source_evidence_ids": source_evidence_ids or [],
            "ttl_minutes": ttl_minutes,
        }
        data = await self._request(
            "POST",
            "/api/v1/guardian/proposals",
            ctx,
            json_body=payload,
            idempotency_key=idempotency_key,
        )
        if "proposal" in data and "decision" in data:
            return ProposalBundle.model_validate(data)
        proposal = PaymentProposal.model_validate(data)
        decision = await self.evaluate_proposal(ctx, proposal.proposal_id)
        return ProposalBundle(
            proposal=proposal,
            decision=decision,
            guardian_mode=GUARDIAN_MODE_HTTP,
            provider_mode="sepay_sandbox"
            if self._settings.PAYMENT_MODE == "sandbox"
            else "mock",
        )

    async def get_proposal(
        self, ctx: RequestContext, proposal_id: str
    ) -> ProposalBundle:
        data = await self._request("GET", f"/api/v1/guardian/proposals/{proposal_id}", ctx)
        return ProposalBundle.model_validate(data)

    async def approve_proposal(
        self,
        ctx: RequestContext,
        proposal_id: str,
        *,
        expected_version: int,
        canonical_terms_hash: str,
        idempotency_key: str | None = None,
        nonce: str | None = None,
        reason: str | None = None,
    ) -> ProposalBundle:
        data = await self._request(
            "POST",
            f"/api/v1/guardian/proposals/{proposal_id}/approve",
            ctx,
            json_body={
                "expected_version": expected_version,
                "canonical_terms_hash": canonical_terms_hash,
                "nonce": nonce or uuid.uuid4().hex,
                "reason": reason,
            },
            idempotency_key=idempotency_key,
        )
        return ProposalBundle.model_validate(data)

    async def reject_proposal(
        self,
        ctx: RequestContext,
        proposal_id: str,
        *,
        expected_version: int | None = None,
        canonical_terms_hash: str | None = None,
        idempotency_key: str | None = None,
        reason: str | None = None,
    ) -> ProposalBundle:
        data = await self._request(
            "POST",
            f"/api/v1/guardian/proposals/{proposal_id}/reject",
            ctx,
            json_body={
                "expected_version": expected_version or 1,
                "canonical_terms_hash": canonical_terms_hash or "",
                "nonce": uuid.uuid4().hex,
                "reason": reason,
            },
            idempotency_key=idempotency_key,
        )
        return ProposalBundle.model_validate(data)

    async def evaluate_proposal(
        self, ctx: RequestContext, proposal_id: str
    ) -> GuardianDecision:
        data = await self._request(
            "POST", f"/api/v1/guardian/proposals/{proposal_id}/evaluate", ctx
        )
        return GuardianDecision.model_validate(data)

    async def initiate_checkout(
        self,
        ctx: RequestContext,
        payment_or_proposal_id: str,
        *,
        idempotency_key: str | None = None,
        simulate_timeout: bool = False,
    ) -> PaymentStatus:
        data = await self._request(
            "POST",
            f"/api/v1/guardian/payments/{payment_or_proposal_id}/checkout",
            ctx,
            json_body={"simulate_timeout": simulate_timeout} if simulate_timeout else None,
            idempotency_key=idempotency_key,
        )
        return PaymentStatus.model_validate(data)

    async def get_payment_status(
        self, ctx: RequestContext, payment_or_proposal_id: str
    ) -> PaymentStatus:
        data = await self._request(
            "GET", f"/api/v1/guardian/payments/{payment_or_proposal_id}", ctx
        )
        return PaymentStatus.model_validate(data)

    async def process_mock_provider_event(
        self,
        ctx: RequestContext,
        payment_id: str,
        event_id: str,
        amount_vnd: int,
        outcome: Literal["PAID", "FAILED", "CANCELLED", "UNKNOWN"] = "PAID",
        *,
        reason_code: str | None = None,
    ) -> PaymentStatus:
        data = await self._request(
            "POST",
            f"/api/v1/guardian/payments/{payment_id}/mock-event",
            ctx,
            json_body={
                "event_id": event_id,
                "amount_vnd": validate_vnd(amount_vnd, field_name="amount_vnd"),
                "target_state": outcome,
                "reason_code": reason_code,
            },
        )
        return PaymentStatus.model_validate(data)

    async def revoke_authorization(
        self,
        ctx: RequestContext,
        authorization_or_proposal_id: str,
        *,
        idempotency_key: str | None = None,
    ) -> RevocationOutcome:
        data = await self._request(
            "POST",
            f"/api/v1/guardian/authorizations/{authorization_or_proposal_id}/revoke",
            ctx,
            idempotency_key=idempotency_key,
        )
        return RevocationOutcome.model_validate(data)

    async def list_audit_events(
        self, ctx: RequestContext, *, limit: int = 50
    ) -> list[AuditEventRecord]:
        data = await self._request("GET", "/api/v1/audit", ctx, params={"limit": limit})
        items = data.get("items", [])
        return [AuditEventRecord.model_validate(it) for it in items]
