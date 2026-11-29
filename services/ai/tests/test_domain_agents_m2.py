"""M2 Domain assistants & Guardian seam verification tests (worked_example, T16/T17/T18/T27/T29)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.clients.guardian_client import MockGuardianClient
from app.core.contracts import RequestContext
from app.core.errors import ConflictError, ForbiddenError
from app.storage.memory_repo import MemoryRepository
from app.tools import finance_tools, personal_tools, shopping_tools
from tests.conftest import (
    TENANT_A_EMPTY_HEADERS,
    TENANT_A_MERCHANT_HEADERS,
    TENANT_A_PERSONAL_HEADERS,
    TENANT_B_PERSONAL_HEADERS,
)

_WORKED_PATH = Path(__file__).resolve().parents[3] / "packages" / "contracts" / "fixtures" / "worked_example.json"


@pytest.mark.asyncio
async def test_shopping_max_three_options_and_worked_example_affordability(
    tenant_a_ctx: RequestContext,
) -> None:
    worked = json.loads(_WORKED_PATH.read_text(encoding="utf-8"))
    repo = MemoryRepository(seed=True)

    # Search catalog returns <= 3 items with fee-inclusive VND
    search_res = await shopping_tools.search_catalog(
        tenant_a_ctx, repo, query="bàn phím", max_price_vnd=1_500_000
    )
    assert 1 <= len(search_res["items"]) <= 3
    assert all(it["total_vnd"] <= 1_500_000 for it in search_res["items"])

    ledger = await finance_tools.get_ledger_summary(tenant_a_ctx, repo, month="2026-11")
    assert ledger["budget_vnd"] == worked["budget"]["budget_vnd"] == 3_000_000
    assert ledger["spent_vnd"] == worked["budget"]["spent_vnd"] == 600_000
    assert ledger["reserved_vnd"] == worked["budget"]["reserved_vnd"] == 100_000
    assert ledger["available_vnd"] == worked["budget"]["available_vnd"] == 2_300_000
    assert ledger["per_tx_cap_vnd"] == worked["budget"]["per_tx_cap_vnd"] == 1_500_000

    # Quote A (1,230,000) -> AFFORDABLE; Quote B (1,510,000) -> EXCEEDS_PER_TX_CAP; Quote C (915,000) -> AFFORDABLE
    aff_a = await finance_tools.calculate_affordability(tenant_a_ctx, repo, 1_230_000, month="2026-11")
    assert aff_a["affordable"] is True
    assert aff_a["verdict"] == "AFFORDABLE"
    assert aff_a["remaining_after_vnd"] == 1_070_000

    aff_b = await finance_tools.calculate_affordability(tenant_a_ctx, repo, 1_510_000, month="2026-11")
    assert aff_b["affordable"] is False
    assert aff_b["verdict"] == "EXCEEDS_PER_TX_CAP"
    assert "PER_TX_CAP_EXCEEDED" in aff_b["reason_codes"]

    aff_over_budget = await finance_tools.calculate_affordability(
        tenant_a_ctx, repo, 2_400_000, per_tx_cap_vnd=3_000_000, month="2026-11"
    )
    assert aff_over_budget["affordable"] is False
    assert "PER_TX_CAP_EXCEEDED" in aff_over_budget["reason_codes"] or "BUDGET_EXCEEDED" in aff_over_budget["reason_codes"]


def test_finance_empty_ledger_and_sales_tenant_b_403(client: TestClient) -> None:
    empty_resp = client.get("/api/v1/finance/summary?proposed_amount_vnd=500000", headers=TENANT_A_EMPTY_HEADERS)
    assert empty_resp.status_code == 200
    eb = empty_resp.json()
    assert eb["empty_ledger"] is True
    assert eb["budget_vnd"] == 0
    assert eb["available_vnd"] == 0
    assert eb["affordability_verdict"] == "INSUFFICIENT_DATA"

    # Sales inventory strictly requires merchant/reviewer role -> personal gets 403
    inv_personal = client.get("/api/v1/sales/inventory", headers=TENANT_A_PERSONAL_HEADERS)
    assert inv_personal.status_code == 403

    # Tenant B cannot access Tenant A order or sales SKU
    order_a = client.post(
        "/api/v1/orders/drafts",
        headers=TENANT_A_PERSONAL_HEADERS,
        json={"sku": "KB-MECH-01", "quantity": 1},
    ).json()
    cross_order = client.get(f"/api/v1/orders/{order_a['order_id']}", headers=TENANT_B_PERSONAL_HEADERS)
    assert cross_order.status_code == 403

    inv_b_sku = client.get("/api/v1/sales/inventory?sku=KB-MECH-01", headers=TENANT_B_PERSONAL_HEADERS)
    assert inv_b_sku.status_code == 403

    inv_merchant_a = client.get("/api/v1/sales/inventory?sku=KB-MECH-01", headers=TENANT_A_MERCHANT_HEADERS)
    assert inv_merchant_a.status_code == 200
    assert inv_merchant_a.json()["items"][0]["sku"] == "KB-MECH-01"


@pytest.mark.asyncio
async def test_personal_asia_ho_chi_minh_and_t27_paid_order_reminder_dedup(
    tenant_a_ctx: RequestContext,
) -> None:
    repo = MemoryRepository(seed=True)
    draft = await personal_tools.draft_task(
        tenant_a_ctx,
        repo,
        "Kiểm tra nhận hàng KB-MECH-01",
        due_at_iso="2026-11-30T14:00:00",
        tz="Asia/Ho_Chi_Minh",
        idempotency_key="task-draft-1",
    )
    # 14:00 +07:00 -> 07:00 UTC
    assert draft["task"]["due_at"].startswith("2026-11-30T07:00:00")
    assert draft["task"]["timezone"] == "Asia/Ho_Chi_Minh"

    # T27: paid-order reminder deduplicated by business_key=(order_id, payment_id)
    r1 = await personal_tools.create_paid_order_reminder(
        tenant_a_ctx,
        repo,
        order_id="ord-paid-1",
        payment_id="pay-paid-1",
        due_at_iso="2026-12-02T09:00:00+07:00",
    )
    r2 = await personal_tools.create_paid_order_reminder(
        tenant_a_ctx,
        repo,
        order_id="ord-paid-1",
        payment_id="pay-paid-1",
        due_at_iso="2026-12-02T09:00:00+07:00",
    )
    assert r1["reminder"]["id"] == r2["reminder"]["id"]
    listed = await personal_tools.list_reminders(tenant_a_ctx, repo)
    assert listed["count"] == 1


@pytest.mark.asyncio
async def test_guardian_seam_zero_provider_calls_before_approval_deny_stale_revoke_and_t18_t16_t17(
    tenant_a_ctx: RequestContext,
    tenant_b_ctx: RequestContext,
) -> None:
    repo = MemoryRepository(seed=True)
    guardian = MockGuardianClient(repo=repo)

    # 1. Over-cap KB-PRO-02 (1,510,000 > 1,500,000) -> DENY & 0 provider calls
    deny_bundle = await guardian.create_proposal(
        tenant_a_ctx,
        order_ref="ord-pro-02",
        quote_ref="quote-kb-pro-02",
        merchant_ref="merchant-a-techshop",
        items=[{"sku": "KB-PRO-02", "name": "Pro", "quantity": 1, "unit_price_vnd": 1_450_000, "line_total_vnd": 1_450_000}],
        fee_vnd=60_000,
    )
    assert deny_bundle.proposal.state == "DENIED"
    assert deny_bundle.decision.decision == "DENY"
    assert "PER_TX_CAP_EXCEEDED" in deny_bundle.decision.reason_codes
    assert deny_bundle.decision.provider_calls_made == 0

    # 2. Valid KB-MECH-01 (1,230,000) -> REVIEW_REQUIRED, 0 provider calls
    prop_bundle = await guardian.create_proposal(
        tenant_a_ctx,
        order_ref="ord-mech-01",
        quote_ref="quote-kb-mech-01",
        merchant_ref="merchant-a-techshop",
        items=[{"sku": "KB-MECH-01", "name": "Keychron K2", "quantity": 1, "unit_price_vnd": 1_200_000, "line_total_vnd": 1_200_000}],
        fee_vnd=30_000,
        idempotency_key="prop-idem-1",
    )
    pid = prop_bundle.proposal.proposal_id
    assert prop_bundle.proposal.state == "REVIEW_REQUIRED"
    assert prop_bundle.decision.provider_calls_made == 0

    # Checkout BEFORE approval -> blocked with 0 provider calls
    with pytest.raises(Exception):
        await guardian.initiate_checkout(tenant_a_ctx, pid)

    # Stale canonical_terms_hash -> ConflictError TERMS_CHANGED, 0 provider calls
    with pytest.raises(ConflictError) as exc_hash:
        await guardian.approve_proposal(
            tenant_a_ctx,
            pid,
            expected_version=1,
            canonical_terms_hash="sha256:tampered",
            nonce="n-1",
        )
    assert exc_hash.value.code == "TERMS_CHANGED"

    # Stale expected_version -> ConflictError STALE_VERSION
    with pytest.raises(ConflictError) as exc_ver:
        await guardian.approve_proposal(
            tenant_a_ctx,
            pid,
            expected_version=99,
            canonical_terms_hash=prop_bundle.proposal.canonical_terms_hash,
            nonce="n-2",
        )
    assert exc_ver.value.code == "STALE_VERSION"

    # Cross-tenant approval -> ForbiddenError
    with pytest.raises(ForbiddenError):
        await guardian.approve_proposal(
            tenant_b_ctx,
            pid,
            expected_version=1,
            canonical_terms_hash=prop_bundle.proposal.canonical_terms_hash,
            nonce="n-b",
        )

    # Approve properly -> AUTHORIZED, provider_calls_count still 0
    approved = await guardian.approve_proposal(
        tenant_a_ctx,
        pid,
        expected_version=1,
        canonical_terms_hash=prop_bundle.proposal.canonical_terms_hash,
        idempotency_key="app-idem-1",
        nonce="n-ok",
    )
    assert approved.payment_status is not None
    assert approved.payment_status.state == "AUTHORIZED"
    assert approved.payment_status.provider_calls_count == 0

    # Revoke authorization -> blocks future checkout with 0 provider calls
    revoked = await guardian.revoke_authorization(tenant_a_ctx, approved.authorization_id or pid)
    assert revoked.revoked is True
    assert revoked.blocked_future_checkout is True
    with pytest.raises(ConflictError) as exc_rev:
        await guardian.initiate_checkout(tenant_a_ctx, approved.payment_id or pid)
    assert exc_rev.value.code == "AUTHORIZATION_REVOKED"
    assert guardian._proposals[pid].provider_call_count == 0

    # 3. T18 UNKNOWN timeout + T17 amount mismatch + T16/T29 idempotent PAID replay
    p2 = await guardian.create_proposal(
        tenant_a_ctx,
        order_ref="ord-mech-02",
        quote_ref="quote-kb-mech-01",
        merchant_ref="merchant-a-techshop",
        items=[{"sku": "KB-MECH-01", "name": "Keychron K2", "quantity": 1, "unit_price_vnd": 1_200_000, "line_total_vnd": 1_200_000}],
        fee_vnd=30_000,
    )
    app2 = await guardian.approve_proposal(
        tenant_a_ctx,
        p2.proposal.proposal_id,
        expected_version=1,
        canonical_terms_hash=p2.proposal.canonical_terms_hash,
        nonce="n2",
    )
    pay2_id = app2.payment_id or ""
    timeout_status = await guardian.initiate_checkout(
        tenant_a_ctx, pay2_id, idempotency_key="chk-2", simulate_timeout=True
    )
    assert timeout_status.state == "UNKNOWN"
    assert timeout_status.reason_code == "PROVIDER_TIMEOUT"
    assert timeout_status.provider_calls_count == 1

    # Idempotent checkout retry does NOT increment provider_calls_count
    retry_status = await guardian.initiate_checkout(
        tenant_a_ctx, pay2_id, idempotency_key="chk-2", simulate_timeout=True
    )
    assert retry_status.provider_calls_count == 1

    # T17 tampered amount_vnd rejected
    with pytest.raises(ConflictError) as exc_amt:
        await guardian.process_mock_provider_event(
            tenant_a_ctx, pay2_id, event_id="evt-bad-amt", amount_vnd=100_000, outcome="PAID"
        )
    assert exc_amt.value.code == "AMOUNT_MISMATCH"

    # Reconcile UNKNOWN -> PAID once; replay same event_id & new event_id idempotently
    paid1 = await guardian.process_mock_provider_event(
        tenant_a_ctx, pay2_id, event_id="evt-paid-2", amount_vnd=1_230_000, outcome="PAID"
    )
    assert paid1.state == "PAID"
    assert paid1.receipt_ref is not None
    spent_after_1 = guardian._extra_spent[(tenant_a_ctx.tenant_id, tenant_a_ctx.user_id)]
    assert spent_after_1 == 1_230_000

    paid_replay = await guardian.process_mock_provider_event(
        tenant_a_ctx, pay2_id, event_id="evt-paid-2", amount_vnd=1_230_000, outcome="PAID"
    )
    assert paid_replay.state == "PAID"
    assert guardian._extra_spent[(tenant_a_ctx.tenant_id, tenant_a_ctx.user_id)] == 1_230_000
