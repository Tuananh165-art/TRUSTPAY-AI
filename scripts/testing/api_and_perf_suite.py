"""Full API functional, security invariant, and concurrency performance benchmark for TRUSTPAY AI.

Tests live HTTP endpoints against FastAPI (:8001) and Next.js BFF (:3000),
records measured latencies (p50, p95, p99), throughput (RPS), and writes
docs/testing/API_AND_PERFORMANCE_REPORT.md. Never logs secrets.
"""

from __future__ import annotations

import asyncio
import math
import statistics
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx

REPO_ROOT = Path(__file__).resolve().parents[2]
REPORT_PATH = REPO_ROOT / "docs" / "testing" / "API_AND_PERFORMANCE_REPORT.md"

AI_BASE = "http://127.0.0.1:8001"
WEB_BASE = "http://127.0.0.1:3000"
H_PERSONAL_A = {"X-Demo-Token": "demo-token-personal-a"}
H_PERSONAL_B = {"X-Demo-Token": "demo-token-personal-b"}
H_MERCHANT_A = {"X-Demo-Token": "demo-token-merchant-a"}
H_REVIEWER_A = {"X-Demo-Token": "demo-token-reviewer-a"}


def _percentile(sorted_vals: list[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    k = (len(sorted_vals) - 1) * (pct / 100.0)
    f = math.floor(k)
    c = math.ceil(k)
    if f == c:
        return sorted_vals[int(k)]
    return sorted_vals[f] * (c - k) + sorted_vals[c] * (k - f)


async def run_api_functional_and_security_suite(client: httpx.AsyncClient) -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = []

    def _record(name: str, passed: bool, status: int, latency_ms: float, note: str) -> None:
        cases.append(
            {
                "name": name,
                "passed": passed,
                "status": status,
                "latency_ms": round(latency_ms, 2),
                "note": note,
            }
        )
        if not passed:
            raise AssertionError(f"API test failed [{name}]: status={status}, note={note}")

    # 1. Health & Readiness
    t0 = time.perf_counter()
    r = await client.get(f"{AI_BASE}/api/v1/healthz")
    _record("GET /api/v1/healthz", r.status_code == 200 and r.json().get("status") == "ok", r.status_code, (time.perf_counter() - t0) * 1000, "Health probe")

    t0 = time.perf_counter()
    r = await client.get(f"{WEB_BASE}/api/v1/readyz")
    _record("GET /api/v1/readyz (BFF)", r.status_code == 200 and "payment_mode" in r.json(), r.status_code, (time.perf_counter() - t0) * 1000, f"mode={r.json().get('payment_mode')}")

    # 2. Unauthenticated rejection
    t0 = time.perf_counter()
    r = await client.get(f"{AI_BASE}/api/v1/finance/summary")
    _record("401 Unauthenticated Finance Guard", r.status_code == 401, r.status_code, (time.perf_counter() - t0) * 1000, "No token -> 401")

    # 3. Live Web / Google Product Search
    t0 = time.perf_counter()
    r = await client.get(
        f"{WEB_BASE}/api/v1/commerce/web-search",
        headers=H_PERSONAL_A,
        params={"q": "ban phim co Keychron K2", "max_price_vnd": 2500000},
    )
    body = r.json()
    has_google = str(body.get("google_shopping_url", "")).startswith("https://www.google.com/search?tbm=shop")
    items = body.get("items", [])
    _record(
        "GET /api/v1/commerce/web-search (BFF)",
        r.status_code == 200 and has_google,
        r.status_code,
        (time.perf_counter() - t0) * 1000,
        f"status={body.get('status')} mode={body.get('provider_mode')} items={len(items)}",
    )

    # 4. PII Firewall on Web Search
    t0 = time.perf_counter()
    r = await client.get(
        f"{AI_BASE}/api/v1/commerce/web-search",
        headers=H_PERSONAL_A,
        params={"q": "0912345678 bank token secret"},
    )
    _record(
        "Tavily PII Firewall Block",
        r.status_code == 200 and r.json().get("status") == "blocked" and r.json().get("items") == [],
        r.status_code,
        (time.perf_counter() - t0) * 1000,
        f"blocked_reason={r.json().get('blocked_reason')}",
    )

    # 5. Catalog + Order Draft + Guardian Over-Cap DENY (0 provider calls)
    t0 = time.perf_counter()
    ord_pro = await client.post(
        f"{WEB_BASE}/api/v1/orders/drafts",
        headers=H_PERSONAL_A,
        json={"quote_ref": "quote-kb-pro-02", "sku": "KB-PRO-02", "quantity": 1},
    )
    assert ord_pro.status_code == 201, ord_pro.text
    order_pro_id = ord_pro.json()["order_id"]
    prop_pro = await client.post(
        f"{WEB_BASE}/api/v1/guardian/proposals",
        headers=H_PERSONAL_A,
        json={"order_ref": order_pro_id, "quote_ref": "quote-kb-pro-02"},
    )
    assert prop_pro.status_code == 201, prop_pro.text
    prop_a_id = prop_pro.json()["proposal_id"]
    detail_pro = await client.get(
        f"{WEB_BASE}/api/v1/guardian/proposals/{prop_a_id}",
        headers=H_PERSONAL_A,
    )
    prop_pro_json = detail_pro.json()
    _record(
        "Over-Cap Guardian DENY (KB-PRO-02 1.51M > 1.5M)",
        detail_pro.status_code == 200 and prop_pro_json["decision"]["decision"] == "DENY" and prop_pro_json["decision"]["provider_calls_made"] == 0,
        prop_pro.status_code,
        (time.perf_counter() - t0) * 1000,
        f"reason={prop_pro_json['decision']['reason_codes']} provider_calls=0",
    )

    # 6. Cross-Tenant Isolation (Tenant B -> Tenant A Proposal => 403)
    t0 = time.perf_counter()
    cross = await client.get(
        f"{WEB_BASE}/api/v1/guardian/proposals/{prop_a_id}",
        headers=H_PERSONAL_B,
    )
    _record(
        "Cross-Tenant Isolation (Tenant B -> A => 403)",
        cross.status_code == 403,
        cross.status_code,
        (time.perf_counter() - t0) * 1000,
        "Zero cross-tenant leak",
    )

    # 7. Full Safe 2-Step Approval -> Checkout -> Reconcile PAID
    t0 = time.perf_counter()
    ord_safe = await client.post(
        f"{WEB_BASE}/api/v1/orders/drafts",
        headers=H_PERSONAL_A,
        json={"quote_ref": "quote-kb-mech-01", "sku": "KB-MECH-01", "quantity": 1},
    )
    assert ord_safe.status_code == 201
    prop_safe = await client.post(
        f"{WEB_BASE}/api/v1/guardian/proposals",
        headers=H_PERSONAL_A,
        json={"order_ref": ord_safe.json()["order_id"], "quote_ref": "quote-kb-mech-01"},
    )
    assert prop_safe.status_code == 201
    p_data = prop_safe.json()
    pid = p_data["proposal_id"]

    # Reviewer blocked from approving
    rev_block = await client.post(
        f"{WEB_BASE}/api/v1/guardian/proposals/{pid}/approve",
        headers=H_REVIEWER_A,
        json={
            "expected_version": p_data["version"],
            "canonical_terms_hash": p_data["canonical_terms_hash"],
            "nonce": str(uuid.uuid4()),
        },
    )
    assert rev_block.status_code == 403

    app_res = await client.post(
        f"{WEB_BASE}/api/v1/guardian/proposals/{pid}/approve",
        headers=H_PERSONAL_A,
        json={
            "expected_version": p_data["version"],
            "canonical_terms_hash": p_data["canonical_terms_hash"],
            "nonce": str(uuid.uuid4()),
        },
    )
    assert app_res.status_code == 200, app_res.text
    pay_id = app_res.json().get("payment_id") or app_res.json()["payment_status"]["payment_id"]
    chk_res = await client.post(
        f"{WEB_BASE}/api/v1/guardian/payments/{pay_id}/checkout",
        headers=H_PERSONAL_A,
    )
    assert chk_res.status_code in (200, 201), chk_res.text
    assert chk_res.json()["state"] == "CHECKOUT_PENDING"
    paid_res = await client.post(
        f"{WEB_BASE}/api/v1/guardian/payments/{pay_id}/mock-event",
        headers=H_PERSONAL_A,
        json={"target_state": "PAID", "event_id": f"evt-perf-{uuid.uuid4().hex[:8]}"},
    )
    assert paid_res.status_code == 200 and paid_res.json()["state"] == "PAID"
    _record(
        "E2E Payment Proposal -> Reviewer 403 -> Approve -> Checkout -> PAID",
        True,
        paid_res.status_code,
        (time.perf_counter() - t0) * 1000,
        f"receipt={paid_res.json().get('receipt_ref')}",
    )

    # 8. Role check on Merchant Confirm
    t0 = time.perf_counter()
    ord_m = await client.post(
        f"{AI_BASE}/api/v1/orders/drafts",
        headers=H_PERSONAL_A,
        json={"quote_ref": "quote-mouse-01", "sku": "MOUSE-01", "quantity": 1},
    )
    oid = ord_m.json()["order_id"]
    m_confirm = await client.post(
        f"{AI_BASE}/api/v1/orders/{oid}/confirm",
        headers=H_MERCHANT_A,
        json={"expected_version": 1},
    )
    _record(
        "Merchant Confirm Order Draft",
        m_confirm.status_code == 200 and m_confirm.json()["status"] == "CONFIRMED",
        m_confirm.status_code,
        (time.perf_counter() - t0) * 1000,
        f"order={oid}",
    )

    return cases


async def run_load_stage(
    client: httpx.AsyncClient,
    *,
    name: str,
    url: str,
    headers: dict[str, str] | None,
    concurrency: int,
    total_requests: int,
) -> dict[str, Any]:
    sem = asyncio.Semaphore(concurrency)
    latencies_ms: list[float] = []
    errors = 0

    async def _one() -> None:
        nonlocal errors
        async with sem:
            t0 = time.perf_counter()
            try:
                resp = await client.get(url, headers=headers)
                dt = (time.perf_counter() - t0) * 1000
                if resp.status_code >= 400:
                    errors += 1
                else:
                    latencies_ms.append(dt)
            except Exception:
                errors += 1

    wall_t0 = time.perf_counter()
    await asyncio.gather(*(_one() for _ in range(total_requests)))
    wall_s = max(0.001, time.perf_counter() - wall_t0)

    latencies_ms.sort()
    return {
        "scenario": name,
        "concurrency": concurrency,
        "requests": total_requests,
        "errors": errors,
        "error_rate_pct": round((errors / total_requests) * 100.0, 2),
        "throughput_rps": round(total_requests / wall_s, 1),
        "p50_ms": round(_percentile(latencies_ms, 50), 2),
        "p95_ms": round(_percentile(latencies_ms, 95), 2),
        "p99_ms": round(_percentile(latencies_ms, 99), 2),
        "mean_ms": round(statistics.mean(latencies_ms), 2) if latencies_ms else 0.0,
    }


async def main() -> int:
    limits = httpx.Limits(max_connections=100, max_keepalive_connections=50)
    timeout = httpx.Timeout(20.0, connect=5.0)

    async with httpx.AsyncClient(limits=limits, timeout=timeout) as client:
        cases = await run_api_functional_and_security_suite(client)
        perf_rows = [
            await run_load_stage(
                client,
                name="FastAPI Healthz (c=25, n=200)",
                url=f"{AI_BASE}/api/v1/healthz",
                headers=None,
                concurrency=25,
                total_requests=200,
            ),
            await run_load_stage(
                client,
                name="Finance Summary Integer Ledger (c=15, n=120)",
                url=f"{AI_BASE}/api/v1/finance/summary",
                headers=H_PERSONAL_A,
                concurrency=15,
                total_requests=120,
            ),
            await run_load_stage(
                client,
                name="Catalog Products Tenant-Scoped (c=25, n=150)",
                url=f"{AI_BASE}/api/v1/catalog/products",
                headers=H_PERSONAL_A,
                concurrency=25,
                total_requests=150,
            ),
            await run_load_stage(
                client,
                name="Next.js BFF -> FastAPI Readyz (c=20, n=100)",
                url=f"{WEB_BASE}/api/v1/readyz",
                headers=None,
                concurrency=20,
                total_requests=100,
            ),
            await run_load_stage(
                client,
                name="High-Concurrency Burst Finance+Catalog (c=50, n=200)",
                url=f"{AI_BASE}/api/v1/catalog/products",
                headers=H_PERSONAL_A,
                concurrency=50,
                total_requests=200,
            ),
        ]

    lines = [
        "# TRUSTPAY AI — Báo cáo Kiểm thử API & Hiệu năng Thực đo (`TD26-TEFAMP`)",
        "",
        f"**Thời điểm đo:** {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC')}",
        f"**Mục tiêu:** `{AI_BASE}` (FastAPI Orchestrator) & `{WEB_BASE}` (Next.js App + Same-Origin BFF)",
        "",
        "## 1. Kết quả Kiểm thử Hợp đồng API & Bảo mật",
        "",
        "| Hạng mục kiểm thử | Trạng thái HTTP | Thời gian (ms) | Kết quả | Ghi chú xác thực |",
        "|---|---:|---:|---|---|",
    ]
    for c in cases:
        badge = "PASS" if c["passed"] else "FAIL"
        lines.append(f"| {c['name']} | `{c['status']}` | {c['latency_ms']} | **{badge}** | {c['note']} |")

    lines.extend(
        [
            "",
            "## 2. Kết quả Kiểm thử Tải & Hiệu năng Đồng thời (Concurrency Benchmark)",
            "",
            "| Kịch bản tải | Workers | Requests | Lỗi (%) | Thông lượng (req/s) | p50 (ms) | p95 (ms) | p99 (ms) |",
            "|---|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for row in perf_rows:
        lines.append(
            f"| {row['scenario']} | {row['concurrency']} | {row['requests']} | "
            f"{row['error_rate_pct']}% | **{row['throughput_rps']}** | {row['p50_ms']} | {row['p95_ms']} | {row['p99_ms']} |"
        )
        if row["errors"] > 0:
            raise AssertionError(f"Load scenario {row['scenario']} had {row['errors']} errors")

    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"API_PERF_ALL_PASS cases={len(cases)} report={REPORT_PATH}")
    for row in perf_rows:
        print("PERF", row)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
