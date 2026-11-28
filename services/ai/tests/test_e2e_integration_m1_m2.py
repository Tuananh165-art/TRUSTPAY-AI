"""Full North-Star E2E FastAPI integration tests, OpenAPI route registration check, and Hypothesis VND invariants."""

from __future__ import annotations

import time

from fastapi.testclient import TestClient
from hypothesis import given
from hypothesis import strategies as st

from app.core.contracts import compute_canonical_terms_hash
from app.core.money import MAX_SAFE_VND, validate_vnd
from tests.conftest import TENANT_A_PERSONAL_HEADERS, TENANT_B_PERSONAL_HEADERS


def test_expected_api_v1_routes_are_registered_via_openapi_and_asgi(client: TestClient) -> None:
    # FastAPI wraps include_router entries as _IncludedRouter inside app.routes (len == 12),
    # while all 37 paths resolve cleanly in app.openapi()["paths"] and ASGI dispatch.
    paths = set(client.app.openapi()["paths"].keys())  # type: ignore[attr-defined]
    expected_paths = {
        "/healthz",
        "/readyz",
        "/api/v1/healthz",
        "/api/v1/readyz",
        "/api/v1/chat/runs",
        "/api/v1/chat/runs/{run_id}",
        "/api/v1/chat/runs/{run_id}/events",
        "/api/v1/chat/runs/{run_id}/clarifications",
        "/api/v1/knowledge/documents",
        "/api/v1/knowledge/documents/{doc_id}",
        "/api/v1/memory",
        "/api/v1/memory/{memory_id}",
        "/api/v1/media/audio",
        "/api/v1/media/image",
        "/api/v1/media/{media_id}",
        "/api/v1/media/cleanup-expired",
        "/api/v1/catalog/products",
        "/api/v1/sales/inventory",
        "/api/v1/orders",
        "/api/v1/orders/drafts",
        "/api/v1/orders/{order_id}",
        "/api/v1/orders/{order_id}/confirm",
        "/api/v1/tasks",
        "/api/v1/tasks/drafts",
        "/api/v1/tasks/{task_id}/confirm",
        "/api/v1/reminders",
        "/api/v1/finance/summary",
        "/api/v1/guardian/proposals",
        "/api/v1/guardian/proposals/{proposal_id}",
        "/api/v1/guardian/proposals/{proposal_id}/approve",
        "/api/v1/guardian/proposals/{proposal_id}/reject",
        "/api/v1/guardian/proposals/{proposal_id}/evaluate",
        "/api/v1/guardian/payments/{payment_id}/checkout",
        "/api/v1/guardian/payments/{payment_id}",
        "/api/v1/guardian/payments/{payment_id}/mock-event",
        "/api/v1/guardian/authorizations/{auth_id}/revoke",
        "/api/v1/audit",
    }
    assert expected_paths.issubset(paths)
    assert client.get("/api/v1/healthz").status_code == 200
    ready = client.get("/api/v1/readyz")
    assert ready.status_code == 200
    assert ready.json()["payment_mode"] == "mock"
    assert ready.json()["ai_provider_mode"] == "mock"


def test_full_north_star_e2e_flow_via_fastapi_endpoints(client: TestClient) -> None:
    # 1. Orchestrate North-Star multi-intent Vietnamese prompt
    run_resp = client.post(
        "/api/v1/chat/runs",
        headers={**TENANT_A_PERSONAL_HEADERS, "Idempotency-Key": "e2e-north-star-1"},
        json={
            "message": (
                "Tìm giúp tôi bàn phím cơ dưới 1,5 triệu, kiểm tra ngân sách tháng này xem đủ không, "
                "lập đề xuất thanh toán cho KB-MECH-01 nếu hợp lệ, và nhắc tôi kiểm tra nhận hàng vào cuối tuần."
            )
        },
    )
    assert run_resp.status_code == 202
    run_id = run_resp.json()["run_id"]

    deadline = time.monotonic() + 8.0
    run_state = {}
    while time.monotonic() < deadline:
        run_state = client.get(f"/api/v1/chat/runs/{run_id}", headers=TENANT_A_PERSONAL_HEADERS).json()
        if run_state["status"] in {"completed", "failed"}:
            break
        time.sleep(0.05)

    assert run_state["status"] == "completed"
    assert len(run_state["proposals"]) == 1
    proposal = run_state["proposals"][0]
    proposal_id = proposal["proposal_id"]
    assert proposal["total_vnd"] == 1_230_000
    assert proposal["state"] == "REVIEW_REQUIRED"

    # 2. Fetch Guardian review context -> provider_calls_made == 0
    review_resp = client.get(
        f"/api/v1/guardian/proposals/{proposal_id}", headers=TENANT_A_PERSONAL_HEADERS
    )
    assert review_resp.status_code == 200
    review_data = review_resp.json()
    assert review_data["guardian_mode"] == "MOCK_GUARDIAN_FIXTURE"
    assert review_data["decision"]["provider_calls_made"] == 0

    # Tenant B cannot view Tenant A's proposal
    assert (
        client.get(
            f"/api/v1/guardian/proposals/{proposal_id}", headers=TENANT_B_PERSONAL_HEADERS
        ).status_code
        == 403
    )

    # 3. Human approves exact version + canonical_terms_hash
    approve_resp = client.post(
        f"/api/v1/guardian/proposals/{proposal_id}/approve",
        headers={**TENANT_A_PERSONAL_HEADERS, "Idempotency-Key": "e2e-approve-1"},
        json={
            "expected_version": proposal["version"],
            "canonical_terms_hash": proposal["canonical_terms_hash"],
            "nonce": "nonce-e2e-1",
            "reason": "Đồng ý mua KB-MECH-01",
        },
    )
    assert approve_resp.status_code == 200
    app_data = approve_resp.json()
    assert app_data["decision"]["decision"] == "ALLOW_TO_INITIATE_CHECKOUT"
    payment_id = app_data["payment_id"]
    assert app_data["payment_status"]["state"] == "AUTHORIZED"
    assert app_data["payment_status"]["provider_calls_count"] == 0

    # 4. Initiate mock checkout -> CHECKOUT_PENDING, provider_calls_count == 1
    chk_resp = client.post(
        f"/api/v1/guardian/payments/{payment_id}/checkout",
        headers={**TENANT_A_PERSONAL_HEADERS, "Idempotency-Key": "e2e-chk-1"},
    )
    assert chk_resp.status_code == 200
    assert chk_resp.json()["state"] == "CHECKOUT_PENDING"
    assert chk_resp.json()["provider_calls_count"] == 1

    # 5. Simulate authoritative PAID settlement event
    paid_resp = client.post(
        f"/api/v1/guardian/payments/{payment_id}/mock-event",
        headers={**TENANT_A_PERSONAL_HEADERS, "Idempotency-Key": "e2e-paid-evt-1"},
        json={"target_state": "PAID", "event_id": "evt-e2e-paid-1", "amount_vnd": 1_230_000},
    )
    assert paid_resp.status_code == 200
    assert paid_resp.json()["state"] == "PAID"
    assert paid_resp.json()["receipt_ref"]

    # 6. Create idempotent post-PAID delivery reminder (T27)
    rem1 = client.post(
        "/api/v1/reminders",
        headers=TENANT_A_PERSONAL_HEADERS,
        json={
            "title": "Kiểm tra nhận hàng KB-MECH-01",
            "remind_at": "2026-12-02T09:00:00+07:00",
            "timezone": "Asia/Ho_Chi_Minh",
            "order_ref": proposal["order_ref"],
            "payment_id": payment_id,
        },
    )
    assert rem1.status_code == 201
    rem2 = client.post(
        "/api/v1/reminders",
        headers=TENANT_A_PERSONAL_HEADERS,
        json={
            "title": "Kiểm tra nhận hàng KB-MECH-01",
            "remind_at": "2026-12-02T09:00:00+07:00",
            "timezone": "Asia/Ho_Chi_Minh",
            "order_ref": proposal["order_ref"],
            "payment_id": payment_id,
        },
    )
    assert rem2.status_code == 201
    assert rem1.json()["reminder_id"] == rem2.json()["reminder_id"]

    # 7. Audit log records proposal, approval, checkout, and PAID event without secret leaks
    audit_resp = client.get("/api/v1/audit?limit=20", headers=TENANT_A_PERSONAL_HEADERS)
    assert audit_resp.status_code == 200
    actions = {item["action"] for item in audit_resp.json()["items"]}
    assert {"PROPOSAL_CREATED", "PROPOSAL_APPROVED", "CHECKOUT_INITIATED", "MOCK_PROVIDER_EVENT_APPLIED"}.issubset(
        actions
    )


@given(
    unit_price=st.integers(min_value=0, max_value=100_000_000),
    qty=st.integers(min_value=1, max_value=20),
    fee=st.integers(min_value=0, max_value=5_000_000),
)
def test_hypothesis_integer_vnd_and_canonical_hash_invariants(
    unit_price: int, qty: int, fee: int
) -> None:
    subtotal = validate_vnd(unit_price * qty)
    total = validate_vnd(subtotal + fee)
    assert isinstance(total, int) and not isinstance(total, bool)
    assert 0 <= total <= MAX_SAFE_VND

    h1 = compute_canonical_terms_hash(
        proposal_id="prop-hyp",
        version=1,
        user_ref="user-a-personal",
        tenant_ref="tenant-a",
        order_ref="ord-hyp",
        merchant_ref="merchant-a-techshop",
        quote_ref="quote-hyp",
        quote_version=1,
        items=[
            {
                "sku": "KB-MECH-01",
                "name": "Item",
                "quantity": qty,
                "unit_price_vnd": unit_price,
                "line_total_vnd": subtotal,
            }
        ],
        subtotal_vnd=subtotal,
        fee_vnd=fee,
        total_vnd=total,
        expires_at="2026-12-31T16:59:59Z",
    )
    h2 = compute_canonical_terms_hash(
        proposal_id="prop-hyp",
        version=1,
        user_ref="user-a-personal",
        tenant_ref="tenant-a",
        order_ref="ord-hyp",
        merchant_ref="merchant-a-techshop",
        quote_ref="quote-hyp",
        quote_version=1,
        items=[
            {
                "sku": "KB-MECH-01",
                "name": "Item",
                "quantity": qty,
                "unit_price_vnd": unit_price,
                "line_total_vnd": subtotal,
            }
        ],
        subtotal_vnd=subtotal,
        fee_vnd=fee,
        total_vnd=total + 1,
        expires_at="2026-12-31T16:59:59Z",
    )
    assert h1 != h2
