"""Real 2-process A2A Sales exchange, SSRF allowlist rejection, and auth 401 tests (T08)."""

from __future__ import annotations

import asyncio
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

from app.a2a.auth import (
    UntrustedPeerError,
    mint_a2a_service_token,
    validate_trusted_peer_url,
)
from app.clients.sales_a2a_client import SalesA2AClient
from app.core.errors import AppError, ProviderError

_AI_SERVICE_DIR = Path(__file__).resolve().parents[1]


def _pick_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


async def _wait_health(base_url: str, timeout_s: float = 15.0) -> dict:
    deadline = time.monotonic() + timeout_s
    async with httpx.AsyncClient(timeout=2.0) as client:
        while time.monotonic() < deadline:
            try:
                r = await client.get(f"{base_url}/healthz")
                if r.status_code == 200:
                    return r.json()
            except Exception:
                pass
            await asyncio.sleep(0.2)
    raise TimeoutError(f"Sales A2A server not healthy at {base_url}")


@pytest.mark.parametrize(
    "bad_url",
    [
        "http://169.254.169.254",
        "http://169.254.169.254/latest/meta-data",
        "http://10.0.0.5:8002",
        "http://192.168.1.50:8002",
        "https://evil.example.com",
        "http://user:pass@127.0.0.1:8002",
        "http://127.0.0.1:8002/?redirect=http://evil.com",
        "file:///etc/passwd",
    ],
)
def test_ssrf_allowlist_rejects_untrusted_peers(bad_url: str) -> None:
    with pytest.raises(UntrustedPeerError):
        validate_trusted_peer_url(bad_url, allowed_peers=["http://127.0.0.1:8002"])


@pytest.mark.asyncio
async def test_real_two_process_sales_a2a_exchange_and_negative_controls_t08() -> None:
    port = _pick_free_port()
    base_url = f"http://127.0.0.1:{port}"
    secret = "test-a2a-shared-secret-value-123"

    env = os.environ.copy()
    env.update(
        {
            "APP_ENV": "development",
            "PAYMENT_MODE": "mock",
            "ENABLE_LIVE_PAYMENTS": "false",
            "AI_PROVIDER_MODE": "mock",
            "STORAGE_BACKEND": "memory",
            "A2A_SHARED_SECRET": secret,
            "A2A_SALES_URL": base_url,
            "A2A_TRUSTED_PEERS": base_url,
        }
    )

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
        cwd=str(_AI_SERVICE_DIR),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )

    try:
        health = await _wait_health(base_url)
        assert health["status"] == "ok"
        assert health["service"] == "sales-a2a"
        assert proc.pid != os.getpid()

        client = SalesA2AClient(
            base_url=base_url,
            allowed_peers=[base_url],
            shared_secret=secret,
            timeout_seconds=8.0,
        )

        # 1. AgentCard discovery + authenticated JSON-RPC quote exchange
        card = await client.discover_agent_card()
        assert any(s.id == "merchant_catalog_quote" for s in card.skills)

        exchange = await client.request_catalog_quote(
            tenant_id="tenant-a",
            query="bàn phím",
            max_price_vnd=1_500_000,
            request_id="req-t08-001",
            step_id="step-t08-001",
        )
        assert exchange.task_state == "TASK_STATE_COMPLETED"
        skus = {q.sku for q in exchange.quotes}
        assert {"KB-COMPACT-03", "KB-MECH-01"}.issubset(skus)
        assert "KB-PRO-02" not in skus
        assert all(ev.trust_class == "UNTRUSTED_A2A_PEER" for ev in exchange.evidence)
        assert exchange.trace["auth_header"] == "Bearer [REDACTED]"

        # 2. Invalid Bearer token -> HTTP 401
        async with httpx.AsyncClient(timeout=5.0) as raw_http:
            unauth = await raw_http.post(
                f"{base_url}/",
                headers={"Authorization": "Bearer wrong.token.sig"},
                json={"jsonrpc": "2.0", "id": "1", "method": "SendMessage", "params": {}},
            )
            assert unauth.status_code == 401
            assert unauth.json()["code"] == "UNAUTHORIZED"

        # 3. Untrusted peer URL rejected before network call
        with pytest.raises(UntrustedPeerError):
            await client.request_catalog_quote(
                tenant_id="tenant-a",
                query="bàn phím",
                peer_url="http://169.254.169.254",
            )

        # 4. Cross-tenant token mismatch rejected
        tenant_b_token = mint_a2a_service_token(
            tenant_id="tenant-b",
            request_id="req-t08-cross",
            secret=secret,
        )
        with pytest.raises((AppError, ProviderError)):
            await client.request_catalog_quote(
                tenant_id="tenant-a",
                query="bàn phím",
                request_id="req-t08-cross",
                override_token=tenant_b_token,
            )
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)
