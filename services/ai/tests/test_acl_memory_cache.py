"""Tests for ToolRegistry ACL/budget, consent-gated Memory deletion (T28), and Redis outage cache fallback (T21)."""

from __future__ import annotations

import pytest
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
