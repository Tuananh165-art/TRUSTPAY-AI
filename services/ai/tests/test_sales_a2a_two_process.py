"""Real 2-process A2A Sales exchange, SSRF allowlist rejection, and auth 401 tests (T08)."""

from __future__ import annotations

import asyncio
import importlib.util
import io
import os
import socket
import subprocess
import sys
import time
from types import SimpleNamespace
from pathlib import Path
from contextlib import redirect_stdout

import httpx
import pytest

from app.a2a.auth import (
    UntrustedPeerError,
    mint_a2a_service_token,
    validate_trusted_peer_url,
)
from app.clients.guardian_client import MockGuardianClient
from app.clients import sales_a2a_client as sales_a2a_module
from app.clients.sales_a2a_client import SalesA2AClient
from app.core.errors import AppError, ProviderError
from app.graphs.subgraphs import DomainStepExecutor, build_default_tool_registry
from app.llm.mock_providers import MockLLMProvider
from app.rag.pipeline import AgenticRAGPipeline
from app.rag.retrieval import HybridRetriever
from app.rag.tavily_tool import TavilyPublicSearchTool
from app.storage.memory_repo import MemoryRepository
from app.tools.registry import ToolBudgetTracker

_AI_SERVICE_DIR = Path(__file__).resolve().parents[1]
_REPO_ROOT = _AI_SERVICE_DIR.parents[1]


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
async def test_smoke_a2a_report_includes_runtime_sdk_version_and_quote_evidence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = _REPO_ROOT / "scripts" / "smoke" / "smoke_a2a.py"
    spec = importlib.util.spec_from_file_location("trustpay_smoke_a2a", path)
    assert spec is not None and spec.loader is not None
    smoke = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(smoke)
    monkeypatch.setenv("A2A_SHARED_SECRET", "synthetic-a2a-smoke-secret")

    report = await smoke.run_smoke()

    assert report["a2a_sdk_version"] == "1.3.1"
    assert report["two_process_verified"] is True
    assert report["positive_exchange"]["quotes"]
    assert report["positive_exchange"]["evidence"]
    assert report["negative_tests"]["unauthenticated_http_status"] == 401


def test_smoke_cli_prints_report_on_legacy_windows_console(monkeypatch: pytest.MonkeyPatch) -> None:
    path = _REPO_ROOT / "scripts" / "smoke" / "smoke_a2a.py"
    spec = importlib.util.spec_from_file_location("trustpay_smoke_a2a_console", path)
    assert spec is not None and spec.loader is not None
    smoke = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(smoke)

    async def fake_run_smoke():
        return {"status": "PASS", "note": "đã xác minh"}

    monkeypatch.setattr(smoke, "run_smoke", fake_run_smoke)
    buffer = io.BytesIO()
    console = io.TextIOWrapper(buffer, encoding="cp1252")
    with redirect_stdout(console):
        smoke.main()
        console.flush()
    assert b"\\u0111\\u00e3 x\\u00e1c minh" in buffer.getvalue()


@pytest.mark.asyncio
async def test_a2a_timeout_returns_safe_partial(tenant_a_ctx) -> None:
    repo = MemoryRepository(seed=True)
    embedder = MockLLMProvider(embedding_dim=768)
    rag = AgenticRAGPipeline(
        HybridRetriever(repo, embedder),
        TavilyPublicSearchTool(api_key=""),
    )
    registry = build_default_tool_registry(repo, rag, MockGuardianClient(repo=repo))

    class _TimedOutSalesPeer:
        async def request_catalog_quote(self, **_kwargs):  # type: ignore[no-untyped-def]
            raise ProviderError("secret-free synthetic timeout", code="A2A_TIMEOUT")

    executor = DomainStepExecutor(
        repo=repo,
        tool_registry=registry,
        sales_a2a_client=_TimedOutSalesPeer(),  # type: ignore[arg-type]
    )
    result = await executor.execute_step(
        tenant_a_ctx,
        {"agent_id": "shopping", "step_id": "shopping-timeout"},
        normalized_input="Tìm bàn phím",
        parsed_budget_vnd=1_500_000,
        budget_tracker=ToolBudgetTracker(),
    )

    agent_result = result["agent_result"]
    assert agent_result["status"] == "completed"
    assert result["quotes"]
    assert agent_result["metrics"]["fallback_used"] is True
    assert "sales_a2a_timeout" in agent_result["warnings"]
    assert "synthetic timeout" not in str(result)


@pytest.mark.asyncio
async def test_a2a_client_timeout_is_bounded_and_redacted(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, object] = {}

    async def fake_discover(self, *, peer_url, httpx_client):  # type: ignore[no-untyped-def]
        return SimpleNamespace(name="synthetic-sales-peer")

    class _TimedOutA2AClient:
        async def send_message(self, _request, *, context):  # type: ignore[no-untyped-def]
            captured["timeout"] = context.timeout
            raise httpx.ReadTimeout("synthetic-secret-and-private-query")
            yield  # pragma: no cover

    async def fake_create_client(_card, *, client_config):  # type: ignore[no-untyped-def]
        captured["streaming"] = client_config.streaming
        captured["polling"] = client_config.polling
        return _TimedOutA2AClient()

    monkeypatch.setattr(SalesA2AClient, "discover_agent_card", fake_discover)
    monkeypatch.setattr(sales_a2a_module, "create_client", fake_create_client)
    client = SalesA2AClient(
        base_url="http://127.0.0.1:8002",
        allowed_peers=["http://127.0.0.1:8002"],
        shared_secret="synthetic-a2a-secret",
        timeout_seconds=1.25,
    )

    with pytest.raises(ProviderError) as exc:
        await client.request_catalog_quote(
            tenant_id="tenant-a",
            query="keyboard",
            request_id="req-timeout-test",
            step_id="step-timeout-test",
        )

    assert exc.value.code == "A2A_TIMEOUT"
    assert "synthetic-secret-and-private-query" not in str(exc.value)
    assert captured == {"timeout": 1.25, "streaming": False, "polling": False}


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
