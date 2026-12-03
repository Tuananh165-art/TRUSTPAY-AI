"""M2 Domain assistants & Guardian seam verification tests (worked_example, T16/T17/T18/T27/T29)."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.clients.guardian_client import MockGuardianClient
from app.core.contracts import RequestContext, validate_against_schema
from app.core.errors import ConflictError, ForbiddenError
from app.graphs.subgraphs import build_default_tool_registry
from app.storage.base import (
    ForbiddenTenantError,
    IdempotencyConflictError,
    OrderItemInput,
    VersionConflictError,
)
from app.storage.memory_repo import MemoryRepository
from app.tools import finance_tools, personal_tools, sales_tools, shopping_tools
from tests.conftest import (
    TENANT_A_EMPTY_HEADERS,
    TENANT_A_MERCHANT_HEADERS,
    TENANT_A_PERSONAL_HEADERS,
    TENANT_B_PERSONAL_HEADERS,
)

_WORKED_PATH = Path(__file__).resolve().parents[3] / "packages" / "contracts" / "fixtures" / "worked_example.json"


@pytest.mark.asyncio
async def test_fee_inclusive_bound_and_stale_quote_blocks_confirm(
    tenant_a_ctx: RequestContext,
    tenant_a_merchant_ctx: RequestContext,
) -> None:
    compared = shopping_tools.compare_quotes(
        [
            {"sku": "KB-MECH-01", "unit_price_vnd": 1_200_000, "fee_vnd": 30_000, "stock_available": 2},
            {"sku": "KB-PRO-02", "unit_price_vnd": 1_450_000, "fee_vnd": 60_000, "stock_available": 2},
        ],
        per_tx_cap_vnd=1_500_000,
        available_vnd=2_300_000,
    )
    by_sku = {item["sku"]: item for item in compared["compared"]}
    assert by_sku["KB-MECH-01"]["total_vnd"] == 1_230_000
    assert by_sku["KB-MECH-01"]["eligible"] is True
    assert by_sku["KB-PRO-02"]["total_vnd"] == 1_510_000
    assert by_sku["KB-PRO-02"]["eligible"] is False
    assert by_sku["KB-PRO-02"]["policy_hint"] == "PER_TX_CAP_EXCEEDED"

    repo = MemoryRepository(seed=True)
    quote = await repo.create_quote(
        tenant_a_ctx.tenant_id,
        tenant_a_ctx.user_id,
        "KB-MECH-01",
    )
    with pytest.raises(VersionConflictError, match="quote"):
        await repo.create_order_draft(
            tenant_a_ctx.tenant_id,
            tenant_a_ctx.user_id,
            quote.merchant_id,
            [OrderItemInput(product_id_or_sku="KB-COMPACT-03", quantity=quote.quantity)],
            quote_id=quote.id,
        )
    order = await repo.create_order_draft(
        tenant_a_ctx.tenant_id,
        tenant_a_ctx.user_id,
        quote.merchant_id,
        [OrderItemInput(product_id_or_sku=quote.sku, quantity=quote.quantity)],
        quote_id=quote.id,
    )
    product = await repo.get_product(tenant_a_ctx.tenant_id, quote.product_id)
    repo._products[product.id] = product.model_copy(
        update={"version": product.version + 1, "unit_price_vnd": product.unit_price_vnd + 1}
    )

    with pytest.raises(VersionConflictError, match="quote"):
        await repo.confirm_order(
            tenant_a_ctx.tenant_id,
            tenant_a_merchant_ctx.user_id,
            order.id,
            expected_version=order.version,
        )


@pytest.mark.asyncio
async def test_sales_confirm_is_owner_and_idempotent(
    tenant_a_ctx: RequestContext,
    tenant_a_merchant_ctx: RequestContext,
) -> None:
    repo = MemoryRepository(seed=True)
    quote = await repo.create_quote(
        tenant_a_ctx.tenant_id,
        tenant_a_ctx.user_id,
        "KB-MECH-01",
    )
    draft = await sales_tools.draft_order(
        tenant_a_ctx,
        repo,
        quote.id,
        [OrderItemInput(product_id_or_sku=quote.sku, quantity=quote.quantity)],
    )
    order_id = draft["order"]["id"]
    assert draft["order"]["status"] == "DRAFT"
    preview = sales_tools.draft_customer_reply(tenant_a_ctx, draft["order"])
    assert preview["preview_only"] is True
    assert preview["auto_sent"] is False

    with pytest.raises(ForbiddenTenantError):
        await sales_tools.confirm_order(tenant_a_ctx, repo, order_id, expected_version=1)

    confirmed = await sales_tools.confirm_order(
        tenant_a_merchant_ctx,
        repo,
        order_id,
        expected_version=1,
        idempotency_key="sales-confirm-fixture",
    )
    replay = await sales_tools.confirm_order(
        tenant_a_merchant_ctx,
        repo,
        order_id,
        expected_version=1,
        idempotency_key="sales-confirm-fixture",
    )
    assert confirmed["order"]["status"] == "CONFIRMED"
    assert confirmed["order"]["version"] == 2
    assert replay["order"] == confirmed["order"]

    with pytest.raises(IdempotencyConflictError):
        await sales_tools.confirm_order(
            tenant_a_merchant_ctx,
            repo,
            order_id,
            expected_version=2,
            idempotency_key="sales-confirm-fixture",
        )


@pytest.mark.asyncio
async def test_finance_vietnam_month_boundary_and_empty(
    tenant_a_ctx: RequestContext,
    tenant_a_empty_ctx: RequestContext,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        finance_tools,
        "utc_now",
        lambda: datetime(2026, 11, 30, 17, 0, tzinfo=timezone.utc),
    )
    repo = MemoryRepository(seed=True)

    current_month = await finance_tools.get_ledger_summary(tenant_a_ctx, repo)
    assert current_month["month_key"] == "2026-12"
    assert current_month["budget_vnd"] == 3_000_000
    assert current_month["spent_vnd"] == 600_000
    assert current_month["reserved_vnd"] == 100_000
    assert current_month["available_vnd"] == 2_300_000

    previous_month = await finance_tools.get_ledger_summary(
        tenant_a_ctx, repo, month="2026-11"
    )
    assert previous_month["budget_vnd"] == 3_000_000
    assert previous_month["spent_vnd"] == 600_000
    assert previous_month["reserved_vnd"] == 100_000
    assert previous_month["available_vnd"] == 2_300_000

    empty_ledger = await finance_tools.get_ledger_summary(tenant_a_empty_ctx, repo)
    assert empty_ledger["month_key"] == "2026-12"
    assert empty_ledger["empty_ledger"] is True
    assert empty_ledger["available_vnd"] == 0
    assert empty_ledger["warnings"]


@pytest.mark.asyncio
async def test_task_requires_exact_confirmation_and_paid_reminder_consent(
    tenant_a_ctx: RequestContext,
) -> None:
    repo = MemoryRepository(seed=True)
    draft = await personal_tools.draft_task(
        tenant_a_ctx,
        repo,
        "Nhận bàn phím",
        due_at_iso="2026-12-03T09:00:00",
        tz="Asia/Ho_Chi_Minh",
    )
    task = draft["task"]
    assert task["status"] == "DRAFT"
    assert task["version"] == 1
    with pytest.raises(VersionConflictError):
        await personal_tools.confirm_task(
            tenant_a_ctx, repo, task["id"], expected_version=2
        )
    confirmed = await personal_tools.confirm_task(
        tenant_a_ctx,
        repo,
        task["id"],
        expected_version=1,
        idempotency_key="confirm-task-fixture",
    )
    replay = await personal_tools.confirm_task(
        tenant_a_ctx,
        repo,
        task["id"],
        expected_version=1,
        idempotency_key="confirm-task-fixture",
    )
    assert confirmed["task"]["status"] == "CONFIRMED"
    assert confirmed["task"]["version"] == 2
    assert replay["task"] == confirmed["task"]

    no_consent = await personal_tools.create_paid_order_reminder(
        tenant_a_ctx,
        repo,
        order_id="ord-consent-fixture",
        payment_id="pay-consent-fixture",
        due_at_iso="2026-12-03T09:00:00+07:00",
    )
    assert no_consent["status"] == "consent_required"
    assert no_consent["reminder"] is None

    no_eta = await personal_tools.create_paid_order_reminder(
        tenant_a_ctx,
        repo,
        order_id="ord-consent-fixture",
        payment_id="pay-consent-fixture",
        consent_confirmed=True,
    )
    assert no_eta["status"] == "clarify_required"
    assert no_eta["reminder"] is None
    assert (await personal_tools.list_reminders(tenant_a_ctx, repo))["count"] == 0

    reminder = await personal_tools.create_paid_order_reminder(
        tenant_a_ctx,
        repo,
        order_id="ord-consent-fixture",
        payment_id="pay-consent-fixture",
        due_at_iso="2026-12-03T09:00:00+07:00",
        consent_confirmed=True,
    )
    replay_reminder = await personal_tools.create_paid_order_reminder(
        tenant_a_ctx,
        repo,
        order_id="ord-consent-fixture",
        payment_id="pay-consent-fixture",
        due_at_iso="2026-12-03T09:00:00+07:00",
        consent_confirmed=True,
    )
    assert reminder["status"] == "completed"
    assert replay_reminder["reminder"]["id"] == reminder["reminder"]["id"]
    assert (await personal_tools.list_reminders(tenant_a_ctx, repo))["count"] == 1


@pytest.mark.asyncio
async def test_payment_agent_has_only_read_and_propose(
    tenant_a_ctx: RequestContext,
) -> None:
    repo = MemoryRepository(seed=True)
    quote = await repo.create_quote(
        tenant_a_ctx.tenant_id,
        tenant_a_ctx.user_id,
        "KB-MECH-01",
    )
    order = await repo.create_order_draft(
        tenant_a_ctx.tenant_id,
        tenant_a_ctx.user_id,
        quote.merchant_id,
        [OrderItemInput(product_id_or_sku=quote.sku, quantity=quote.quantity)],
        quote_id=quote.id,
    )
    guardian = MockGuardianClient(repo=repo)
    registry = build_default_tool_registry(repo, None, guardian)

    specs = registry.list_for_agent("payment")
    names = {spec.name for spec in specs}
    assert specs
    assert {spec.action_class for spec in specs} <= {"READ", "PROPOSE"}
    assert not {"payment_approve", "payment_checkout", "payment_execute"} & names

    result = await registry.invoke(
        ctx=tenant_a_ctx,
        agent_id="payment",
        tool_name="payment_draft_proposal",
        raw_args={"order_id": order.id},
        budget_tracker=registry.new_budget_tracker(),
    )
    assert result["decision"]["provider_calls_made"] == 0
    validate_against_schema(result["proposal"], "payment_proposal")
    assert "API_KEY" not in json.dumps(result["proposal"])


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
        consent_confirmed=True,
    )
    r2 = await personal_tools.create_paid_order_reminder(
        tenant_a_ctx,
        repo,
        order_id="ord-paid-1",
        payment_id="pay-paid-1",
        due_at_iso="2026-12-02T09:00:00+07:00",
        consent_confirmed=True,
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
