"""Tests for ToolRegistry ACL/budget, consent-gated Memory deletion (T28), and Redis outage cache fallback (T21)."""

from __future__ import annotations

import os
import json
import importlib.util
from pathlib import Path

import pytest
import httpx
from pydantic import BaseModel

from app.clients.guardian_client import MockGuardianClient
from app.core.contracts import RequestContext
from app.graphs.subgraphs import build_default_tool_registry
from app.llm.mock_providers import MockLLMProvider
from app.memory.service import ConsentRequiredError, MemoryService
from app.rag.pipeline import AgenticRAGPipeline
from app.rag.retrieval import HybridRetriever
from app.storage.base import CachePolicyError
from app.storage.cache import VersionedCache


@pytest.mark.asyncio
async def test_upstash_rest_cache_ttl_scope_and_outage() -> None:
    from app.storage.upstash import UpstashRestClient

    data: dict[str, str] = {}
    calls: list[list] = []
    def handler(request: httpx.Request) -> httpx.Response:
        command = json.loads(request.content)
        calls.append(command)
        assert request.headers["authorization"] == "Bearer synthetic-token"
        if command[0] == "PING": return httpx.Response(200, json={"result": "PONG"})
        if command[0] == "SET":
            data[command[1]] = command[2]
            return httpx.Response(200, json={"result": "OK"})
        if command[0] == "GET": return httpx.Response(200, json={"result": data.get(command[1])})
        if command[0] == "SCAN": return httpx.Response(200, json={"result": ["0", list(data)]})
        if command[0] == "DEL":
            count = sum(data.pop(key, None) is not None for key in command[1:])
            return httpx.Response(200, json={"result": count})
        return httpx.Response(400)

    client = UpstashRestClient("https://cache.example", "synthetic-token", transport=httpx.MockTransport(handler))
    cache = VersionedCache("upstash-rest", redis_client=client)
    assert await cache.health_check()
    args = dict(ns="retrieval", tenant_id="tenant-a", scope="user-a", locale="vi", payload_or_hash="query")
    await cache.set(**args, value={"answer": "synthetic"}, ttl_seconds=31)
    assert ["EX", 31] == calls[-1][-2:]
    assert await cache.get(**args) == {"answer": "synthetic"}
    other = {**args, "tenant_id": "tenant-b"}
    await cache.set(**other, value={"other": True})
    assert await cache.invalidate_scope("tenant-a", scope="user-a") == 2
    assert await cache.get(**args) is None
    assert await cache.get(**other) == {"other": True}
    await cache.close()

    broken = UpstashRestClient("https://cache.example", "synthetic-token", transport=httpx.MockTransport(lambda _: httpx.Response(503)))
    fallback = VersionedCache("upstash-rest", redis_client=broken)
    await fallback.set(**args, value={"fallback": True})
    assert await fallback.get(**args) == {"fallback": True}
    assert fallback.metrics["redis_fallbacks"] >= 2
    await fallback.close()
from app.storage.memory_repo import MemoryRepository
from app.tools.registry import ToolBudgetExceededError, ToolPermissionError, ToolRegistry


class _DummyArgs(BaseModel):
    q: str = "x"


def test_tool_registry_forbids_payment_execute_and_enforces_allowlist() -> None:
    registry = ToolRegistry()
    with pytest.raises(ValueError, match="PAYMENT_EXECUTE"):
        registry.register(
            name="evil_pay",
            description="Forbidden live execute",
            action_class="PAYMENT_EXECUTE",
            allowed_agents={"payment"},
            input_model=_DummyArgs,
            handler=lambda ctx, args: {},
        )

    repo = MemoryRepository(seed=True)
    embedder = MockLLMProvider()
    pipeline = AgenticRAGPipeline(HybridRetriever(repo, embedder))
    guardian = MockGuardianClient(repo=repo)
    default_reg = build_default_tool_registry(repo, pipeline, guardian)
    for spec in default_reg._tools.values():
        assert spec.action_class in {"READ", "PROPOSE", "CONFIRMED_WRITE"}


@pytest.mark.asyncio
async def test_tool_registry_budgets_and_agent_allowlist(tenant_a_ctx: RequestContext) -> None:
    repo = MemoryRepository(seed=True)
    embedder = MockLLMProvider()
    pipeline = AgenticRAGPipeline(HybridRetriever(repo, embedder))
    guardian = MockGuardianClient(repo=repo)
    registry = build_default_tool_registry(repo, pipeline, guardian, per_agent_max_calls=4, global_max_calls=12)

    tracker = registry.new_budget_tracker()
    # Shopping cannot call payment_draft_proposal
    with pytest.raises(ToolPermissionError):
        await registry.invoke(
            ctx=tenant_a_ctx,
            agent_id="shopping",
            tool_name="payment_draft_proposal",
            raw_args={"order_id": "ord-1"},
            budget_tracker=tracker,
        )

    # Per-agent max calls = 4
    for _ in range(4):
        await registry.invoke(
            ctx=tenant_a_ctx,
            agent_id="shopping",
            tool_name="shopping_search_catalog",
            raw_args={"query": "bàn phím"},
            budget_tracker=tracker,
        )
    with pytest.raises(ToolBudgetExceededError):
        await registry.invoke(
            ctx=tenant_a_ctx,
            agent_id="shopping",
            tool_name="shopping_search_catalog",
            raw_args={"query": "bàn phím"},
            budget_tracker=tracker,
        )

    # Global max calls = 12 across agents (4 already used by shopping)
    for _ in range(4):
        await registry.invoke(
            ctx=tenant_a_ctx,
            agent_id="finance",
            tool_name="finance_get_ledger_summary",
            raw_args={},
            budget_tracker=tracker,
        )
    for _ in range(4):
        await registry.invoke(
            ctx=tenant_a_ctx,
            agent_id="personal",
            tool_name="personal_list_tasks",
            raw_args={},
            budget_tracker=tracker,
        )
    with pytest.raises(ToolBudgetExceededError, match="Global run tool budget exhausted"):
        await registry.invoke(
            ctx=tenant_a_ctx,
            agent_id="payment",
            tool_name="payment_list_orders",
            raw_args={},
            budget_tracker=tracker,
        )


@pytest.mark.asyncio
async def test_memory_consent_and_t28_delete_invalidates_cache(
    tenant_a_ctx: RequestContext,
    tenant_b_ctx: RequestContext,
) -> None:
    repo = MemoryRepository(seed=True)
    cache = VersionedCache(redis_client=None)
    mem_svc = MemoryService(repo, cache)

    with pytest.raises(ConsentRequiredError):
        await mem_svc.save_memory(
            tenant_a_ctx,
            scope="preference",
            memory_key="preferred_switch",
            memory_value={"switch": "brown"},
            consent_confirmed=False,
        )

    saved = await mem_svc.save_memory(
        tenant_a_ctx,
        scope="preference",
        memory_key="preferred_switch",
        memory_value={"switch": "brown"},
        consent_confirmed=True,
    )
    assert len(await mem_svc.list_memories(tenant_a_ctx)) == 1
    assert len(await mem_svc.list_memories(tenant_b_ctx)) == 0

    await cache.set(
        ns="retrieval",
        tenant_id=tenant_a_ctx.tenant_id,
        scope=f"user:{tenant_a_ctx.user_id}",
        locale="vi-VN",
        payload_or_hash="switch-pref",
        value={"cached": True},
    )
    assert (
        await cache.get(
            ns="retrieval",
            tenant_id=tenant_a_ctx.tenant_id,
            scope=f"user:{tenant_a_ctx.user_id}",
            locale="vi-VN",
            payload_or_hash="switch-pref",
        )
        == {"cached": True}
    )

    deleted_count = await mem_svc.delete_memory(tenant_a_ctx, memory_id=saved.id)
    assert deleted_count == 1
    assert await mem_svc.list_memories(tenant_a_ctx) == []
    # Versioned cache key must miss immediately after delete (T28)
    assert (
        await cache.get(
            ns="retrieval",
            tenant_id=tenant_a_ctx.tenant_id,
            scope=f"user:{tenant_a_ctx.user_id}",
            locale="vi-VN",
            payload_or_hash="switch-pref",
        )
        is None
    )


@pytest.mark.asyncio
async def test_cache_forbids_financial_namespaces_and_falls_back_on_redis_outage_t21() -> None:
    class _BrokenRedis:
        async def get(self, key: str) -> str | None:
            raise ConnectionError("redis down")

        async def set(self, key: str, value: str, ex: int = 300) -> None:
            raise ConnectionError("redis down")

        async def aclose(self) -> None:
            return None

    cache = VersionedCache(redis_client=_BrokenRedis())

    for forbidden_ns in ("finance", "budget", "payment", "approval", "guardian", "auth", "session"):
        with pytest.raises(CachePolicyError):
            await cache.set(
                ns=forbidden_ns,
                tenant_id="tenant-a",
                scope="user:user-a-personal",
                locale="vi-VN",
                payload_or_hash="k1",
                value={"secret": 1},
            )

    # Redis outage gracefully falls back to in-process TTL cache
    await cache.set(
        ns="retrieval",
        tenant_id="tenant-a",
        scope="user:user-a-personal",
        locale="vi-VN",
        payload_or_hash="faq-1",
        value={"hits": ["ok"]},
    )
    got = await cache.get(
        ns="retrieval",
        tenant_id="tenant-a",
        scope="user:user-a-personal",
        locale="vi-VN",
        payload_or_hash="faq-1",
    )
    assert got == {"hits": ["ok"]}
    assert cache.metrics["redis_fallbacks"] >= 2


@pytest.mark.integration
@pytest.mark.asyncio
async def test_redis_hit_delete_outage_keeps_authority(
    tenant_a_ctx: RequestContext,
    tenant_b_ctx: RequestContext,
) -> None:
    redis_url = os.getenv("TRUSTPAY_TEST_REDIS_URL")
    if not redis_url:
        pytest.skip("TRUSTPAY_TEST_REDIS_URL is not configured")

    repo = MemoryRepository(seed=True)
    cache = VersionedCache(redis_url)
    independent_cache = VersionedCache(redis_url)
    memory = MemoryService(repo, cache)
    try:
        assert await cache.health_check() is True
        await cache.set(
            ns="retrieval",
            tenant_id=tenant_a_ctx.tenant_id,
            scope=f"user:{tenant_a_ctx.user_id}",
            locale="vi-VN",
            payload_or_hash="redis-hit-delete-outage",
            value={"tenant": "A"},
        )
        assert await independent_cache.get(
            ns="retrieval",
            tenant_id=tenant_a_ctx.tenant_id,
            scope=f"user:{tenant_a_ctx.user_id}",
            locale="vi-VN",
            payload_or_hash="redis-hit-delete-outage",
        ) == {"tenant": "A"}
        assert independent_cache.metrics["hits"] == 1
        assert await independent_cache.get(
            ns="retrieval",
            tenant_id=tenant_b_ctx.tenant_id,
            scope=f"user:{tenant_b_ctx.user_id}",
            locale="vi-VN",
            payload_or_hash="redis-hit-delete-outage",
        ) is None

        saved = await memory.save_memory(
            tenant_a_ctx,
            scope="preference",
            memory_key="redis-delete-check",
            memory_value={"label": "synthetic"},
            consent_confirmed=True,
        )
        await cache.set(
            ns="retrieval",
            tenant_id=tenant_a_ctx.tenant_id,
            scope=f"user:{tenant_a_ctx.user_id}",
            locale="vi-VN",
            payload_or_hash="memory-delete-check",
            value={"stale": True},
        )
        assert await independent_cache.get(
            ns="retrieval",
            tenant_id=tenant_a_ctx.tenant_id,
            scope=f"user:{tenant_a_ctx.user_id}",
            locale="vi-VN",
            payload_or_hash="memory-delete-check",
        ) == {"stale": True}
        assert await memory.delete_memory(tenant_a_ctx, memory_id=saved.id) == 1
        assert await independent_cache.get(
            ns="retrieval",
            tenant_id=tenant_a_ctx.tenant_id,
            scope=f"user:{tenant_a_ctx.user_id}",
            locale="vi-VN",
            payload_or_hash="memory-delete-check",
        ) is None

        await cache.set(
            ns="retrieval",
            tenant_id=tenant_a_ctx.tenant_id,
            scope=f"user:{tenant_a_ctx.user_id}",
            locale="vi-VN",
            payload_or_hash="outage-fallback",
            value={"tenant": "A"},
        )
        redis = await cache._get_redis()
        assert redis is not None
        await redis.aclose()
        assert await cache.get(
            ns="retrieval",
            tenant_id=tenant_a_ctx.tenant_id,
            scope=f"user:{tenant_a_ctx.user_id}",
            locale="vi-VN",
            payload_or_hash="outage-fallback",
        ) == {"tenant": "A"}
        for namespace in ("budget", "payment", "auth"):
            with pytest.raises(CachePolicyError):
                await cache.set(
                    ns=namespace,
                    tenant_id=tenant_a_ctx.tenant_id,
                    scope=f"user:{tenant_a_ctx.user_id}",
                    locale="vi-VN",
                    payload_or_hash="must-not-cache",
                    value={"state": "synthetic"},
                )
    finally:
        await cache.close()
        await independent_cache.close()


@pytest.mark.asyncio
async def test_redis_seed_redacts_connection_and_skips_authoritative_state(
    monkeypatch, capsys
) -> None:
    script_path = Path(__file__).resolve().parents[3] / "scripts" / "seed_redis.py"
    spec = importlib.util.spec_from_file_location("trustpay_seed_redis", script_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    calls = []

    class FakeCache:
        metrics = {"sets": 0}

        def __init__(self, redis_url):
            assert "synthetic-secret" in redis_url

        async def set(self, **kwargs):
            calls.append(kwargs)
            self.metrics["sets"] += 1

    monkeypatch.setenv(
        "REDIS_URL", "redis://synthetic-user:synthetic-secret@127.0.0.1:6379/15"
    )
    monkeypatch.setattr(module, "VersionedCache", FakeCache)
    await module.seed_redis()

    output = capsys.readouterr().out
    assert "synthetic-secret" not in output
    assert all(call["ns"] in {"faq", "retrieval"} for call in calls)
    assert not any(
        "finance" in str(call["value"]).lower()
        or "status" in call["value"]
        or "budget" in call["value"]
        for call in calls
    )


@pytest.mark.asyncio
async def test_consent_scope_and_logout_invalidation_both_tenants(
    tenant_a_ctx: RequestContext,
    tenant_b_ctx: RequestContext,
) -> None:
    repo = MemoryRepository(seed=True)
    cache = VersionedCache()
    memories = MemoryService(repo, cache)
    with pytest.raises(ConsentRequiredError):
        await memories.save_memory(
            tenant_a_ctx,
            scope="preference",
            memory_key="consent-scope",
            memory_value={"value": "A"},
        )

    saved_a = await memories.save_memory(
        tenant_a_ctx,
        scope="preference",
        memory_key="consent-scope",
        memory_value={"value": "A"},
        consent_confirmed=True,
    )
    saved_b = await memories.save_memory(
        tenant_b_ctx,
        scope="preference",
        memory_key="consent-scope",
        memory_value={"value": "B"},
        consent_confirmed=True,
    )
    for ctx, value in ((tenant_a_ctx, "A"), (tenant_b_ctx, "B")):
        await cache.set(
            ns="retrieval",
            tenant_id=ctx.tenant_id,
            scope=f"user:{ctx.user_id}",
            locale="vi-VN",
            payload_or_hash="consent-scope",
            value={"value": value},
        )

    assert [row.id for row in await memories.list_memories(tenant_a_ctx)] == [saved_a.id]
    assert [row.id for row in await memories.list_memories(tenant_b_ctx)] == [saved_b.id]
    assert await memories.delete_memory(tenant_a_ctx, saved_a.id) == 1
    assert await memories.list_memories(tenant_a_ctx) == []
    assert [row.id for row in await memories.list_memories(tenant_b_ctx)] == [saved_b.id]
    assert await cache.get(
        ns="retrieval",
        tenant_id=tenant_a_ctx.tenant_id,
        scope=f"user:{tenant_a_ctx.user_id}",
        locale="vi-VN",
        payload_or_hash="consent-scope",
    ) is None
    assert await cache.get(
        ns="retrieval",
        tenant_id=tenant_b_ctx.tenant_id,
        scope=f"user:{tenant_b_ctx.user_id}",
        locale="vi-VN",
        payload_or_hash="consent-scope",
    ) == {"value": "B"}
