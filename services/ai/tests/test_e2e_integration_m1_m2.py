"""Full North-Star E2E FastAPI integration tests, OpenAPI route registration check, and Hypothesis VND invariants."""

from __future__ import annotations

import time

from fastapi.testclient import TestClient
from hypothesis import given
from hypothesis import strategies as st

from app.clients.guardian_client import HttpGuardianClient
from app.core.config import Settings
from app.core.contracts import compute_canonical_terms_hash
from app.core.money import MAX_SAFE_VND, validate_vnd
from app.rag.tavily_tool import TavilyPublicSearchTool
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


def test_chat_reuses_thread_without_reusing_deleted_preference(client: TestClient) -> None:
    headers = TENANT_A_PERSONAL_HEADERS
    saved = client.post("/api/v1/memory", headers=headers, json={
        "scope": "preference", "key": "preferred_sku",
        "value": "KB-MECH-01", "consent_granted": True,
    })
    assert saved.status_code == 201
    memory_id = saved.json()["id"]

    def chat(message: str, thread_id: str | None = None) -> dict:
        response = client.post("/api/v1/chat/runs", headers=headers, json={
            "thread_id": thread_id, "message": message,
        })
        assert response.status_code == 202
        url = f"/api/v1/chat/runs/{response.json()['run_id']}"
        assert client.get(f"{url}/events", headers=headers).status_code == 200
        return client.get(url, headers=headers).json()

    first = chat("Tìm bàn phím cơ dưới 1,5 triệu.")
    assert "SKU trùng sở thích đã lưu: KB-MECH-01" in first["final_answer_vi"]
    other_user = client.get(f"/api/v1/chat/runs/{first['run_id']}", headers={
        "X-Demo-Token": "demo-token-reviewer-a",
    })
    assert other_user.status_code == 403
    assert client.delete(f"/api/v1/memory/{memory_id}", headers=headers).is_success

    second = chat("Tìm bàn phím cơ dưới 1,5 triệu.", first["thread_id"])
    assert second["thread_id"] == first["thread_id"]
    assert "SKU trùng sở thích đã lưu" not in second["final_answer_vi"]

    finance = chat("Kiểm tra ngân sách tháng này.", first["thread_id"])
    assert [agent["agent_id"] for agent in finance["agent_results"]] == ["finance"]
    assert finance["proposals"] == []


def test_public_chat_calls_tavily_and_exposes_web_source(client: TestClient, monkeypatch) -> None:
    queries = []

    class PublicSearch:
        def search(self, *, query, **kwargs):
            queries.append(query)
            return {"results": [{
                "url": "https://example.invalid/jupiter",
                "title": "Cực quang trên Sao Mộc",
                "content": "Tài liệu tổng hợp thử nghiệm về cực quang trên Sao Mộc.",
            }]}

    monkeypatch.setattr(
        client.app.state.rag_pipeline, "_tavily_tool",
        TavilyPublicSearchTool(api_key="synthetic-key", client=PublicSearch()),
    )
    response = client.post("/api/v1/chat/runs", headers=TENANT_A_PERSONAL_HEADERS, json={
        "message": "Tra cứu web công khai về hiện tượng cực quang trên Sao Mộc.",
    })
    assert response.status_code == 202
    url = f"/api/v1/chat/runs/{response.json()['run_id']}"
    assert client.get(f"{url}/events", headers=TENANT_A_PERSONAL_HEADERS).status_code == 200
    state = client.get(url, headers=TENANT_A_PERSONAL_HEADERS).json()
    assert len(queries) == 1
    assert any(
        item["trust_class"] == "UNTRUSTED_WEB" and item["source_uri"] == "https://example.invalid/jupiter"
        for item in state["citations"]
    )


def test_sandbox_checkout_delegates_to_guardian_and_blocks_mock_events(client: TestClient, monkeypatch) -> None:
    guardian = HttpGuardianClient(settings=Settings(_env_file=None, PAYMENT_MODE="sandbox"))
    calls = []

    async def request(method, path, ctx, **kwargs):
        calls.append((method, path, ctx.tenant_id))
        return {
            "payment_id": "sandbox-test-payment", "order_ref": "sandbox-test-order",
            "state": "CHECKOUT_PENDING", "provider_mode": "sepay_sandbox",
            "amount_vnd": 915_000, "updated_at": "2026-12-03T00:00:00Z",
        }

    monkeypatch.setattr(guardian, "_request", request)
    monkeypatch.setattr(client.app.state, "guardian_client", guardian)
    url = "/api/v1/guardian/payments/sandbox-test-payment"
    headers = TENANT_A_PERSONAL_HEADERS
    assert client.post(f"{url}/mock-event", headers=headers, json={"target_state": "PAID"}).status_code == 422
    assert client.post(f"{url}/checkout", headers=headers, json={"simulate_timeout": True}).status_code == 422
    result = client.post(f"{url}/checkout", headers=headers)
    assert result.status_code == 200
    assert result.headers["X-Provider-Mode"] == "sepay_sandbox"
    assert result.json()["state"] == "CHECKOUT_PENDING"
    assert calls == [("POST", f"{url}/checkout", "tenant-a")]


def test_full_north_star_e2e_flow_via_fastapi_endpoints(client: TestClient) -> None:
    # 1. Orchestrate North-Star multi-intent Vietnamese prompt
    run_resp = client.post(
        "/api/v1/chat/runs",
        headers={**TENANT_A_PERSONAL_HEADERS, "Idempotency-Key": "e2e-north-star-1"},
        json={
            "message": (
                "Tìm giúp tôi bàn phím cơ dưới 1,5 triệu, kiểm tra ngân sách tháng này xem đủ không, "
                "lập đề xuất thanh toán cho KB-MECH-01 nếu hợp lệ, và tạo bản nháp nhắc kiểm tra bảo hành ngày mai lúc 09:00."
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
    assert "KB-PRO-02" in run_state["final_answer_vi"]
    assert "vượt mức bạn yêu cầu" in run_state["final_answer_vi"]
    assert "chưa mở checkout" in run_state["final_answer_vi"]
    assert "09:00 ngày" in run_state["final_answer_vi"]
    assert "Lịch nhắc chưa được tạo" in run_state["final_answer_vi"]
    assert run_state["evaluation"]["verdict"] in {"pass", "abstain", "review"}
    assert "final_answer" not in run_state["evaluation"]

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

    # 6. Create idempotent post-PAID delivery reminder only with explicit consent (T27)
    rem1 = client.post(
        "/api/v1/reminders",
        headers=TENANT_A_PERSONAL_HEADERS,
        json={
            "title": "Kiểm tra nhận hàng KB-MECH-01",
            "remind_at": "2026-12-02T09:00:00+07:00",
            "timezone": "Asia/Ho_Chi_Minh",
            "order_ref": proposal["order_ref"],
            "payment_id": payment_id,
            "consent_confirmed": True,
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
            "consent_confirmed": True,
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


def test_mock_north_star_happy_deny_unknown(client: TestClient) -> None:
    def create_proposal(order_ref: str, unit_price: int, fee: int) -> dict[str, object]:
        response = client.post(
            "/api/v1/guardian/proposals",
            headers={**TENANT_A_PERSONAL_HEADERS, "Idempotency-Key": f"create-{order_ref}"},
            json={
                "order_ref": order_ref,
                "quote_ref": f"quote-{order_ref}",
                "merchant_ref": "merchant-a-techshop",
                "items": [
                    {
                        "sku": "KB-MECH-01",
                        "name": "Bàn phím cơ fixture",
                        "quantity": 1,
                        "unit_price_vnd": unit_price,
                        "line_total_vnd": unit_price,
                    }
                ],
                "fee_vnd": fee,
            },
        )
        assert response.status_code == 201, response.text
        return response.json()

    def approve(proposal: dict[str, object], suffix: str) -> dict[str, object]:
        response = client.post(
            f"/api/v1/guardian/proposals/{proposal['proposal_id']}/approve",
            headers={**TENANT_A_PERSONAL_HEADERS, "Idempotency-Key": f"approve-{suffix}"},
            json={
                "expected_version": proposal["version"],
                "canonical_terms_hash": proposal["canonical_terms_hash"],
                "nonce": f"nonce-{suffix}",
                "reason": "Đồng ý theo fixture kiểm thử",
            },
        )
        assert response.status_code == 200, response.text
        return response.json()

    # Happy path: no provider call before explicit approval; PAID does not create an unconsented reminder.
    paid_proposal = create_proposal("ord-north-paid", 1_200_000, 30_000)
    assert paid_proposal["state"] == "REVIEW_REQUIRED"
    review = client.get(
        f"/api/v1/guardian/proposals/{paid_proposal['proposal_id']}",
        headers=TENANT_A_PERSONAL_HEADERS,
    )
    assert review.status_code == 200
    assert review.json()["decision"]["provider_calls_made"] == 0
    approved = approve(paid_proposal, "paid")
    assert approved["payment_status"]["provider_calls_count"] == 0
    payment_id = approved["payment_id"]
    checkout = client.post(
        f"/api/v1/guardian/payments/{payment_id}/checkout",
        headers={**TENANT_A_PERSONAL_HEADERS, "Idempotency-Key": "checkout-paid"},
    )
    assert checkout.status_code == 200
    assert checkout.json()["state"] == "CHECKOUT_PENDING"
    assert checkout.json()["provider_calls_count"] == 1
    assert client.get(
        f"/api/v1/guardian/payments/{payment_id}", headers=TENANT_A_PERSONAL_HEADERS
    ).json()["state"] == "CHECKOUT_PENDING"
    paid = client.post(
        f"/api/v1/guardian/payments/{payment_id}/mock-event",
        headers={**TENANT_A_PERSONAL_HEADERS, "Idempotency-Key": "event-paid"},
        json={"target_state": "PAID", "event_id": "evt-north-paid", "amount_vnd": 1_230_000},
    )
    assert paid.status_code == 200
    assert paid.json()["state"] == "PAID"
    assert paid.json()["provider_calls_count"] == 1
    reminders = client.get("/api/v1/reminders", headers=TENANT_A_PERSONAL_HEADERS).json()
    assert reminders["count"] == 0
    no_consent = client.post(
        "/api/v1/reminders",
        headers=TENANT_A_PERSONAL_HEADERS,
        json={
            "title": "Kiểm tra nhận hàng",
            "remind_at": "2026-12-03T09:00:00+07:00",
            "order_ref": "ord-north-paid",
            "payment_id": payment_id,
        },
    )
    assert no_consent.json()["status"] == "consent_required"
    clarification = client.post(
        "/api/v1/reminders",
        headers=TENANT_A_PERSONAL_HEADERS,
        json={
            "title": "Kiểm tra nhận hàng",
            "order_ref": "ord-north-paid",
            "payment_id": payment_id,
            "consent_confirmed": True,
        },
    )
    assert clarification.json()["status"] == "clarify_required"
    reminder = client.post(
        "/api/v1/reminders",
        headers=TENANT_A_PERSONAL_HEADERS,
        json={
            "title": "Kiểm tra nhận hàng",
            "remind_at": "2026-12-03T09:00:00+07:00",
            "order_ref": "ord-north-paid",
            "payment_id": payment_id,
            "consent_confirmed": True,
        },
    )
    assert reminder.status_code == 201
    assert reminder.json()["business_key"] == f"paid_reminder:ord-north-paid:{payment_id}"
    assert client.get("/api/v1/reminders", headers=TENANT_A_PERSONAL_HEADERS).json()["count"] == 1

    # Explicit rejection never reaches checkout.
    denied_proposal = create_proposal("ord-north-denied", 1_200_000, 30_000)
    rejected = client.post(
        f"/api/v1/guardian/proposals/{denied_proposal['proposal_id']}/reject",
        headers={**TENANT_A_PERSONAL_HEADERS, "Idempotency-Key": "reject-denied"},
        json={
            "expected_version": denied_proposal["version"],
            "canonical_terms_hash": denied_proposal["canonical_terms_hash"],
            "nonce": "nonce-denied",
            "reason": "Fixture từ chối",
        },
    )
    assert rejected.status_code == 200
    assert rejected.json()["proposal"]["state"] == "CANCELLED"
    assert rejected.json()["decision"]["decision"] == "DENY"
    assert rejected.json()["decision"]["provider_calls_made"] == 0
    assert rejected.json()["payment_status"] is None

    # An uncertain checkout stays UNKNOWN and cannot be retried into a second call.
    unknown_proposal = create_proposal("ord-north-unknown", 900_000, 30_000)
    unknown_approval = approve(unknown_proposal, "unknown")
    unknown_id = unknown_approval["payment_id"]
    unknown = client.post(
        f"/api/v1/guardian/payments/{unknown_id}/checkout",
        headers={**TENANT_A_PERSONAL_HEADERS, "Idempotency-Key": "checkout-unknown"},
        json={"simulate_timeout": True},
    )
    assert unknown.status_code == 200
    assert unknown.json()["state"] == "UNKNOWN"
    retry = client.post(
        f"/api/v1/guardian/payments/{unknown_id}/checkout",
        headers={**TENANT_A_PERSONAL_HEADERS, "Idempotency-Key": "checkout-unknown-retry"},
    )
    assert retry.status_code == 409
    latest = client.get(
        f"/api/v1/guardian/payments/{unknown_id}", headers=TENANT_A_PERSONAL_HEADERS
    ).json()
    assert latest["state"] == "UNKNOWN"
    assert latest["provider_calls_count"] == 1
    assert client.get("/api/v1/reminders", headers=TENANT_A_PERSONAL_HEADERS).json()["count"] == 1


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
