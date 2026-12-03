"""Two-process end-to-end A2A smoke test for Sales Agent server & client.

Launches `app.sales_a2a_server` as a real OS subprocess on an ephemeral localhost port,
waits for `/healthz`, verifies AgentCard discovery + authenticated `merchant_catalog_quote`,
runs negative tests (untrusted SSRF peer rejection, invalid token 401, cross-tenant denial),
saves redacted exchange JSON, and cleanly terminates the subprocess.
"""

from __future__ import annotations

import asyncio
import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import Any
from importlib.metadata import version as package_version

import httpx

REPO_ROOT = Path(__file__).resolve().parents[2]
AI_SERVICE_DIR = REPO_ROOT / "services" / "ai"
if str(AI_SERVICE_DIR) not in sys.path:
    sys.path.insert(0, str(AI_SERVICE_DIR))

from app.a2a.auth import UntrustedPeerError, mint_a2a_service_token, validate_trusted_peer_url
from app.clients.sales_a2a_client import SalesA2AClient
from app.core.errors import AppError, ProviderError
from app.core.redaction import redact_value

SMOKE_OUTPUT_PATH = REPO_ROOT / "scripts" / "smoke" / "a2a_smoke_exchange.json"


def _pick_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


async def _wait_for_healthz(
    base_url: str, proc: subprocess.Popen[str], timeout_s: float = 45.0
) -> dict[str, Any]:
    deadline = time.monotonic() + timeout_s
    async with httpx.AsyncClient(timeout=2.0) as client:
        while time.monotonic() < deadline:
            if (exit_code := proc.poll()) is not None:
                raise RuntimeError(f"Sales A2A subprocess exited before readiness (exit {exit_code})")
            try:
                resp = await client.get(f"{base_url}/healthz")
                if resp.status_code == 200:
                    return resp.json()
            except Exception:
                pass
            await asyncio.sleep(0.25)
    raise TimeoutError(f"Sales A2A subprocess did not become healthy at {base_url}/healthz")


async def run_smoke() -> dict[str, Any]:
    port = _pick_free_port()
    base_url = f"http://127.0.0.1:{port}"
    shared_secret = os.getenv("A2A_SHARED_SECRET", "dev-a2a-shared-secret-change-me")

    env = os.environ.copy()
    env["APP_ENV"] = "development"
    env["PAYMENT_MODE"] = "mock"
    env["ENABLE_LIVE_PAYMENTS"] = "false"
    env["AI_PROVIDER_MODE"] = "mock"
    env["STORAGE_BACKEND"] = "memory"
    env["A2A_SHARED_SECRET"] = shared_secret
    env["A2A_SALES_URL"] = base_url
    env["A2A_TRUSTED_PEERS"] = base_url

    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "app.sales_a2a_server",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
        ],
        cwd=str(AI_SERVICE_DIR),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )

    try:
        health = await _wait_for_healthz(base_url, proc)

        client = SalesA2AClient(
            base_url=base_url,
            allowed_peers=[base_url],
            shared_secret=shared_secret,
            timeout_seconds=8.0,
        )

        # 1. Positive E2E: AgentCard discovery + authenticated merchant_catalog_quote
        card = await client.discover_agent_card()
        exchange = await client.request_catalog_quote(
            tenant_id="tenant-a",
            query="bàn phím",
            max_price_vnd=1_500_000,
            request_id="req-smoke-a2a-001",
            step_id="step-sales-quote-001",
        )
        assert exchange.task_state == "TASK_STATE_COMPLETED", f"Unexpected state: {exchange.task_state}"
        assert len(exchange.quotes) == 2, f"Expected 2 quotes <= 1.5M VND, got {len(exchange.quotes)}"
        skus = [q.sku for q in exchange.quotes]
        assert "KB-COMPACT-03" in skus and "KB-MECH-01" in skus, f"Unexpected SKUs: {skus}"
        assert "KB-PRO-02" not in skus, "KB-PRO-02 (1,510,000 VND) must be excluded by max_price_vnd=1,500,000"
        assert all(ev.trust_class == "UNTRUSTED_A2A_PEER" for ev in exchange.evidence)

        # 2. Negative Test A (T08 SSRF / untrusted peer URL rejected before HTTP)
        ssrf_blocked = {}
        for bad_url in ("http://169.254.169.254", "http://10.0.0.5:8002", "https://evil.example.com"):
            try:
                validate_trusted_peer_url(bad_url, allowed_peers=[base_url])
                raise AssertionError(f"Expected UntrustedPeerError for {bad_url}")
            except UntrustedPeerError as exc:
                ssrf_blocked[bad_url] = exc.code

        # 3. Negative Test B (Invalid A2A Bearer token -> 401 UNAUTHORIZED)
        async with httpx.AsyncClient(timeout=5.0) as raw_http:
            unauth_resp = await raw_http.post(
                f"{base_url}/",
                headers={"Authorization": "Bearer invalid.token.value"},
                json={"jsonrpc": "2.0", "id": "1", "method": "SendMessage", "params": {}},
            )
            assert unauth_resp.status_code == 401, f"Expected 401, got {unauth_resp.status_code}"
            unauth_body = unauth_resp.json()
            assert unauth_body.get("code") == "UNAUTHORIZED"

        # 4. Negative Test C (Cross-tenant access attempt: Tenant B token querying Tenant A)
        tenant_b_token = mint_a2a_service_token(
            tenant_id="tenant-b",
            request_id="req-smoke-cross-tenant",
            secret=shared_secret,
        )
        cross_tenant_blocked = False
        try:
            await client.request_catalog_quote(
                tenant_id="tenant-a",
                query="bàn phím",
                request_id="req-smoke-cross-tenant",
                step_id="step-cross-tenant",
                override_token=tenant_b_token,
            )
        except (AppError, ProviderError) as exc:
            cross_tenant_blocked = "cross-tenant" in exc.message.lower() or exc.code == "A2A_TASK_FAILED"
        assert cross_tenant_blocked, "Expected cross-tenant request to fail"

        # 5. Edge Test D (Empty query/sku -> TASK_STATE_INPUT_REQUIRED)
        empty_res = await client.request_catalog_quote(
            tenant_id="tenant-a",
            query="",
            request_id="req-smoke-input-req",
            step_id="step-input-req",
        )
        assert empty_res.task_state == "TASK_STATE_INPUT_REQUIRED", (
            f"Expected TASK_STATE_INPUT_REQUIRED, got {empty_res.task_state}"
        )

        # 6. Edge Test E (Malformed JSON-RPC text payload -> TASK_STATE_FAILED)
        valid_token = mint_a2a_service_token(
            tenant_id="tenant-a",
            request_id="req-smoke-malformed",
            secret=shared_secret,
        )
        async with httpx.AsyncClient(timeout=5.0) as raw_http:
            bad_payload_resp = await raw_http.post(
                f"{base_url}/",
                headers={
                    "Authorization": f"Bearer {valid_token}",
                    "A2A-Version": "1.0",
                },
                json={
                    "jsonrpc": "2.0",
                    "id": "malformed-1",
                    "method": "SendMessage",
                    "params": {
                        "message": {
                            "messageId": "msg-malformed-1",
                            "contextId": "req-smoke-malformed",
                            "role": "ROLE_USER",
                            "parts": [{"text": "{malformed-json"}],
                        }
                    },
                },
            )
            assert bad_payload_resp.status_code == 200, bad_payload_resp.text
            bad_json = bad_payload_resp.json()
            result_obj = bad_json.get("result") or {}
            task_obj = result_obj.get("task") if "task" in result_obj else result_obj
            bad_state = (task_obj or {}).get("status", {}).get("state")
            assert bad_state == "TASK_STATE_FAILED", (
                f"Expected TASK_STATE_FAILED, got {bad_state}; body={bad_json}"
            )

        report = redact_value(
            {
                "status": "PASS",
                "two_process_verified": True,
                "a2a_sdk_version": package_version("a2a-sdk"),
                "server_pid": proc.pid,
                "client_pid": os.getpid(),
                "healthz": health,
                "agent_card": {
                    "name": card.name,
                    "version": card.version,
                    "skills": [s.id for s in card.skills],
                    "interfaces": [
                        {
                            "url": i.url,
                            "protocol_binding": i.protocol_binding,
                            "protocol_version": i.protocol_version,
                        }
                        for i in card.supported_interfaces
                    ],
                },
                "positive_exchange": {
                    "trace": exchange.trace,
                    "quotes": [q.model_dump(mode="json") for q in exchange.quotes],
                    "evidence": [ev.model_dump(mode="json") for ev in exchange.evidence],
                },
                "negative_tests": {
                    "ssrf_blocked": ssrf_blocked,
                    "unauthenticated_http_status": unauth_resp.status_code,
                    "unauthenticated_error_code": unauth_body.get("code"),
                    "cross_tenant_blocked": cross_tenant_blocked,
                    "empty_query_task_state": empty_res.task_state,
                    "malformed_payload_task_state": bad_state,
                },
            }
        )
        SMOKE_OUTPUT_PATH.write_text(
            json.dumps(report, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        return report
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)


def main() -> None:
    report = asyncio.run(run_smoke())
    print(json.dumps(report, indent=2, ensure_ascii=True))


if __name__ == "__main__":
    main()
