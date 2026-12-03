"""Unit & integration tests for Live Web / Google Product Search & Shopping upgrade."""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import app.main as app_main
from app.clients.guardian_client import MockGuardianClient
from app.core.config import Settings
from app.core.contracts import AgentResult, RequestContext
from app.evaluation.validators import DeterministicValidator
from app.graphs.orchestrator import TrustPayOrchestrator
from app.graphs.subgraphs import (
    DomainStepExecutor,
    _extract_product_query,
    build_default_tool_registry,
)
from app.llm.factory import create_llm_bundle
from app.rag.pipeline import AgenticRAGPipeline
from app.rag.reranker import Reranker
from app.rag.retrieval import HybridRetriever
from app.rag.tavily_tool import (
    MAX_TAVILY_RESULTS,
    TavilyPublicSearchTool,
    WebProductResult,
    build_google_shopping_url,
    extract_vnd_price_hint,
)
from app.storage.cache import VersionedCache
from app.storage.memory_repo import MemoryRepository
from app.tools.registry import ToolBudgetTracker
from tests.conftest import TENANT_A_PERSONAL_HEADERS


class _SpyProductTavilyClient:
    def __init__(self, results: list[dict] | None = None, *, fail: bool = False) -> None:
        self.calls: list[dict] = []
        self._fail = fail
        self._results = results if results is not None else [
            {
                "url": "https://www.cellphones.com.vn/tai-nghe-sony-wh-1000xm5.html",
                "title": "Tai nghe Sony WH-1000XM5 chính hãng giá 6.490.000đ",
                "content": "Tai nghe chống ồn chủ động Sony WH-1000XM5 chính hãng bảo hành 12 tháng, giá 6.490.000đ tại CellphoneS.",
                "score": 0.92,
            },
            {
                "url": "https://www.cellphones.com.vn/tai-nghe-sony-wh-1000xm5.html",
                "title": "Duplicate URL should be deduped",
                "content": "Duplicate entry",
                "score": 0.85,
            },
            {
                "url": "https://tiki.vn/tai-nghe-sony-wh-1000xm5-p123.html",
                "title": "Sony WH-1000XM5 trên Tiki",
                "content": "Hàng chính hãng Tiki Trading giá 6,79 triệu giao nhanh 2h.",
                "score": 0.88,
            },
            {
                "url": "https://shopee.vn/sony-wh1000xm5",
                "title": "Tai nghe Sony chính hãng",
                "content": "Ưu đãi 950k cho phụ kiện đệm tai đi kèm.",
                "score": 0.81,
            },
        ]

    def search(self, **kwargs):  # type: ignore[no-untyped-def]
        self.calls.append(kwargs)
        if self._fail:
            raise RuntimeError("synthetic tavily outage")
        return {"results": self._results}


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Giá bán 1.290.000đ chính hãng", 1_290_000),
        ("Chỉ từ 1,45 triệu đồng", 1_450_000),
        ("Tai nghe giá 950k tại shop", 950_000),
        ("Ưu đãi còn 890.000 VND", 890_000),
        ("Sản phẩm 2.500.000 đ bảo hành", 2_500_000),
        ("Bàn phím 1tr5 freeship", 1_500_000),
        ("Cáp sạc 299.000 ₫", 299_000),
        ("Màn hình 4K 27 inch giá 6.500.000đ", 6_500_000),
        ("Chuột 16K DPI giá 450.000đ", 450_000),
        ("Phí vận chuyển 500đ không hợp lệ", None),
        ("Giá ảo 900.000.000đ bị loại", None),
        ("Không có thông tin giá trong đoạn này", None),
        ("", None),
    ],
)
def test_extract_vnd_price_hint_cases(text: str, expected: int | None) -> None:
    assert extract_vnd_price_hint(text) == expected


def test_build_google_shopping_url() -> None:
    url = build_google_shopping_url("  tai nghe sony wh-1000xm5  ")
    assert url.startswith("https://www.google.com/search?tbm=shop&q=")
    assert "tai+nghe+sony+wh-1000xm5" in url


@pytest.mark.asyncio
async def test_search_products_dedup_domain_price_and_firewall() -> None:
    spy = _SpyProductTavilyClient()
    tool = TavilyPublicSearchTool(
        api_key="synthetic-tavily-key",
        cache=VersionedCache(""),
        client=spy,
    )

    blocked = await tool.search_products("tai nghe 0912345678")
    assert blocked["status"] == "blocked"
    assert blocked["provider_mode"] == "blocked"
    assert blocked["items"] == []
    assert blocked["evidence"] == []
    assert blocked["blocked_reason"] == "pii_phone_detected"
    assert "[REDACTED_PHONE]" in blocked["query"]
    assert len(spy.calls) == 0

    res = await tool.search_products(
        "tai nghe Sony WH-1000XM5",
        max_price_vnd=7_000_000,
        tenant_id="tenant-a",
    )
    assert res["status"] == "ok"
    assert res["provider_mode"] == "real"
    assert res["query"] == "tai nghe Sony WH-1000XM5"
    assert res["google_shopping_url"] == build_google_shopping_url("tai nghe Sony WH-1000XM5")
    assert len(spy.calls) == 1
    assert spy.calls[0]["max_results"] == 5
    assert "mua chính hãng giá VND" in spy.calls[0]["query"]
    assert "dưới 7,000,000 VND" in spy.calls[0]["query"]

    items = [WebProductResult.model_validate(x) for x in res["items"]]
    assert len(items) == 3  # 4 raw entries with 1 duplicate URL
    assert items[0].domain == "cellphones.com.vn"
    assert items[0].price_hint_vnd == 6_490_000
    assert items[1].domain == "tiki.vn"
    assert items[1].price_hint_vnd == 6_790_000
    assert items[2].domain == "shopee.vn"
    assert items[2].price_hint_vnd == 950_000
    assert all(it.source == "tavily_web" and it.trust_class == "UNTRUSTED_WEB" for it in items)
    assert all(ev.trust_class == "UNTRUSTED_WEB" for ev in res["evidence"])

    # Existing search() default still respects MAX_TAVILY_RESULTS
    plain = await tool.search("public security Vietnam")
    assert plain.status == "ok"
    assert spy.calls[1]["max_results"] == MAX_TAVILY_RESULTS


@pytest.mark.asyncio
async def test_search_products_live_failure_degrades_safely() -> None:
    spy = _SpyProductTavilyClient(fail=True)
    tool = TavilyPublicSearchTool(api_key="synthetic-tavily-key", client=spy)
    res = await tool.search_products("loa bluetooth jbl")
    assert res["status"] == "degraded"
    assert res["provider_mode"] == "degraded"
    assert res["items"] == []
    assert res["evidence"] == []
    assert res["google_shopping_url"] == build_google_shopping_url("loa bluetooth jbl")


def test_commerce_web_search_route_offline_and_configured(
    client: TestClient, safe_settings: Settings
) -> None:
    unauth = client.get("/api/v1/commerce/web-search", params={"q": "tai nghe"})
    assert unauth.status_code in (401, 403)

    # Default offline test app has tavily_tool=None -> returns HTTP 200 unavailable
    offline = client.get(
        "/api/v1/commerce/web-search",
        headers=TENANT_A_PERSONAL_HEADERS,
        params={"q": "loa bluetooth jbl", "max_price_vnd": 1_500_000},
    )
    assert offline.status_code == 200
    body = offline.json()
    assert body["status"] == "unavailable"
    assert body["provider_mode"] == "offline"
    assert body["items"] == []
    assert body["evidence"] == []
    assert body["google_shopping_url"] == build_google_shopping_url("loa bluetooth jbl")

    # Configure app.state.tavily_tool with spy client
    spy = _SpyProductTavilyClient()
    client.app.state.tavily_tool = TavilyPublicSearchTool(  # type: ignore[attr-defined]
        api_key="synthetic-tavily-key",
        cache=VersionedCache(""),
        client=spy,
    )
    live = client.get(
        "/api/v1/commerce/web-search",
        headers=TENANT_A_PERSONAL_HEADERS,
        params={"q": "tai nghe Sony WH-1000XM5", "max_price_vnd": 7_000_000},
    )
    assert live.status_code == 200
    live_body = live.json()
    assert live_body["status"] == "ok"
    assert live_body["provider_mode"] == "real"
    assert len(live_body["items"]) == 3
    assert len(live_body["evidence"]) >= 3
    assert isinstance(live_body["evidence"][0], dict)
    assert live_body["evidence"][0]["trust_class"] == "UNTRUSTED_WEB"

    # Real settings init_app_state wires app.state.tavily_tool
    real_cfg = safe_settings.model_copy(
        update={
            "AI_PROVIDER_MODE": "real",
            "ENABLE_TAVILY_SEARCH": True,
            "TAVILY_API_KEY": "synthetic-real-key",
            "DEEPSEEK_API_KEY": "sk-synthetic",
            "GEMINI_API_KEY": "AIzaSyntheticKey123456",
        }
    )
    real_app = FastAPI()
    app_main.init_app_state(real_app, real_cfg)
    assert isinstance(real_app.state.tavily_tool, TavilyPublicSearchTool)
    assert real_app.state.orchestrator._executor._rag is real_app.state.rag_pipeline


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Tìm bàn phím dưới 1,5 triệu, xem ngân sách", "bàn phím"),
        ("Tìm chuột không dây dưới 500k", "chuột"),
        ("Mua giúp tôi KB-MECH-01", "KB-MECH-01"),
        ("Tìm giúp mình tai nghe Sony WH-1000XM5 dưới 7 triệu", "tai nghe Sony WH-1000XM5"),
        ("Tìm loa bluetooth JBL dưới 2 triệu, kiểm tra ngân sách", "loa bluetooth JBL"),
        ("Gợi ý laptop văn phòng tầm 15 triệu", "laptop văn phòng"),
        ("Mua sạc nhanh Anker 65W", "sạc nhanh Anker 65W"),
        ("Tìm webcam Logitech C920", "webcam Logitech C920"),
        ("Tìm màn hình LG 27 inch", "màn hình LG 27 inch"),
        ("Tìm điện thoại iPhone 15", "điện thoại iPhone 15"),
        ("Tìm tai nghe Sony WH-1000XM5 kèm link mua trên web", "tai nghe Sony WH-1000XM5"),
        ("Tìm loa Marshall Stanmore III trên Google", "loa Marshall Stanmore III"),
    ],
)
def test_extract_product_query_broader_vietnamese_queries(raw: str, expected: str) -> None:
    assert _extract_product_query(raw) == expected


def test_extract_vnd_price_hint_prefers_product_price_over_discount() -> None:
    assert extract_vnd_price_hint("Giảm 200k khi thanh toán · Giá 6.490.000đ chính hãng") == 6_490_000
    assert extract_vnd_price_hint("Đặt cọc 200k · Tổng giá 5.999.000đ") == 5_999_000


def test_deterministic_validator_handles_web_urls_with_numeric_ids_and_model_codes() -> None:
    ev = {
        "web:0:123456": {
            "id": "web:0:123456",
            "source_type": "web_search",
            "source_uri": "https://dienthoaigiakho.vn/tai-nghe-sony-wh-1000xm5-1661155709?spid=PK1",
            "document_version": "web-live",
            "span": "result=0",
            "retrieved_at": "2026-12-03T00:00:00Z",
            "trust_class": "UNTRUSTED_WEB",
            "title": "Tai nghe Sony WH-1000XM5 Chính hãng",
            "snippet": "Giá bán 6.490.000đ chính hãng",
            "stale": False,
        }
    }
    facts = [
        {
            "key": "web_price_hint_vnd:0",
            "value": 6_490_000,
            "unit": "VND",
            "evidence_ids": ["web:0:123456"],
        },
        {
            "key": "web_url:0",
            "value": "https://dienthoaigiakho.vn/tai-nghe-sony-wh-1000xm5-1661155709?spid=PK1",
            "unit": "url",
            "evidence_ids": ["web:0:123456"],
        },
    ]
    ans = (
        "Gợi ý sản phẩm Sony WH-1000XM5 kèm link:\n"
        "- [Tai nghe Sony WH-1000XM5 Chính hãng](https://dienthoaigiakho.vn/tai-nghe-sony-wh-1000xm5-1661155709?spid=PK1) "
        "(dienthoaigiakho.vn) · ~6.490.000 VND [web:0:123456]"
    )
    res = DeterministicValidator().validate(
        candidate_answer=ans,
        evidence_by_id=ev,
        facts=facts,
        tenant_id="tenant-a",
    )
    assert res.passed is True, res.repair_hint


@pytest.mark.asyncio
async def test_shopping_subgraph_and_orchestrator_sse_web_products(
    safe_settings: Settings, tenant_a_ctx: RequestContext
) -> None:
    repo = MemoryRepository(seed=True)
    bundle = create_llm_bundle(safe_settings)
    retriever = HybridRetriever(repo, bundle.embedder, Reranker(mode="lexical_cosine"))
    spy = _SpyProductTavilyClient()
    tavily_tool = TavilyPublicSearchTool(api_key="synthetic-key", client=spy)
    rag_pipeline = AgenticRAGPipeline(retriever, tavily_tool)
    guardian = MockGuardianClient(repo=repo, settings=safe_settings)
    registry = build_default_tool_registry(repo, rag_pipeline, guardian)
    executor = DomainStepExecutor(
        repo=repo,
        tool_registry=registry,
        rag_pipeline=rag_pipeline,
    )
    orchestrator = TrustPayOrchestrator(
        llm_bundle=bundle,
        tool_registry=registry,
        step_executor=executor,
    )

    emitted: list[dict] = []

    async def _collect(event_type: str, **kwargs):  # type: ignore[no-untyped-def]
        emitted.append({"event_type": event_type, **kwargs})

    out = await orchestrator.run(
        tenant_a_ctx,
        run_id="run-web-shop-1",
        thread_id="thr-web-shop-1",
        message="Tìm tai nghe Sony WH-1000XM5 dưới 7 triệu",
        emit_event=_collect,
    )
    assert not out.get("__interrupt__")
    assert out["evaluation"]["verdict"] == "pass"

    shopping_results = [
        r for r in out["agent_results_by_step"].values() if r["agent_id"] == "shopping"
    ]
    assert len(shopping_results) == 1
    # Ensure strict AgentResult contract stays valid (extra="forbid")
    validated_agent = AgentResult.model_validate(shopping_results[0])
    assert "cellphones.com.vn" in validated_agent.summary
    assert "https://www.google.com/search?tbm=shop&q=" in validated_agent.summary

    # Verify DeterministicValidator explicitly passes on the shopping summary & evidence
    val_res = DeterministicValidator().validate(
        candidate_answer=validated_agent.summary,
        evidence_by_id=out["evidence_by_id"],
        facts=validated_agent.facts,
        tenant_id=tenant_a_ctx.tenant_id,
        user_stated_vnd=[7_000_000],
    )
    assert val_res.passed is True, val_res.repair_hint

    # Verify SSE agent.completed carries web_products and google_shopping_url
    completed_events = [
        e for e in emitted
        if e["event_type"] == "agent.completed" and e.get("agent_id") == "shopping"
    ]
    assert len(completed_events) == 1
    payload = completed_events[0]["payload"]
    assert len(payload["web_products"]) == 3
    assert payload["google_shopping_url"] == build_google_shopping_url("tai nghe Sony WH-1000XM5")


@pytest.mark.asyncio
async def test_shopping_subgraph_survives_tavily_exception(
    safe_settings: Settings, tenant_a_ctx: RequestContext
) -> None:
    class _BrokenTavily:
        async def search_products(self, *args, **kwargs):  # type: ignore[no-untyped-def]
            raise RuntimeError("boom")

    repo = MemoryRepository(seed=True)
    bundle = create_llm_bundle(safe_settings)
    rag_pipeline = AgenticRAGPipeline(HybridRetriever(repo, bundle.embedder), _BrokenTavily())  # type: ignore[arg-type]
    guardian = MockGuardianClient(repo=repo, settings=safe_settings)
    registry = build_default_tool_registry(repo, rag_pipeline, guardian)
    executor = DomainStepExecutor(
        repo=repo,
        tool_registry=registry,
        rag_pipeline=rag_pipeline,
    )

    out = await executor.execute_step(
        tenant_a_ctx,
        {"step_id": "step_shop", "agent_id": "shopping", "action_mode": "read", "goal": "find"},
        normalized_input="Tìm bàn phím dưới 1,5 triệu",
        parsed_budget_vnd=1_500_000,
        budget_tracker=ToolBudgetTracker(per_agent_max_calls=4, global_max_calls=12),
    )
    assert out["agent_result"]["status"] == "completed"
    assert "tavily_web_search_unavailable" in out["agent_result"]["warnings"]
    assert len(out["quotes"]) >= 1
