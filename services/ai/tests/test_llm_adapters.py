"""Tests for DeepSeek reasoning_content stripping, Gemini schema fallback, and DEGRADED mode."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from app.core.config import Settings
from app.core.errors import ProviderError
from app.llm.deepseek import DeepSeekAdapter, strip_reasoning_content
from app.llm.factory import create_llm_bundle
from app.llm.gemini import GeminiDecisionRouter, GeminiJudgeAdapter


def test_strip_reasoning_content_recursive() -> None:
    nested = {
        "role": "assistant",
        "content": "ok",
        "reasoning_content": "secret cot",
        "items": [
            {"a": 1, "reasoning_content": "hidden"},
            {"nested": {"reasoning_content": "deep", "keep": "yes"}},
        ],
    }
    cleaned = strip_reasoning_content(nested)
    dumped = json.dumps(cleaned)
    assert "reasoning_content" not in dumped
    assert "secret cot" not in dumped
    assert "hidden" not in dumped
    assert cleaned["items"][1]["nested"]["keep"] == "yes"


@pytest.mark.asyncio
async def test_deepseek_strips_inbound_outbound_and_tool_reasoning_content() -> None:
    captured_messages: list[dict] = []

    class _FakeCompletions:
        async def create(self, **kwargs):  # type: ignore[no-untyped-def]
            captured_messages.extend(kwargs["messages"])
            tool_call = SimpleNamespace(
                id="tc-1",
                function=SimpleNamespace(
                    name="shopping_search_catalog",
                    arguments=json.dumps({"query": "bàn phím", "reasoning_content": "leak"}),
                ),
            )
            msg = SimpleNamespace(
                content="Đã tìm thấy sản phẩm",
                reasoning_content="INTERNAL THOUGHT MUST BE DROPPED",
                tool_calls=[tool_call],
            )
            return SimpleNamespace(
                model="deepseek-chat",
                choices=[SimpleNamespace(message=msg, finish_reason="tool_calls")],
                usage=SimpleNamespace(prompt_tokens=20, completion_tokens=10),
            )

    fake_client = SimpleNamespace(chat=SimpleNamespace(completions=_FakeCompletions()))
    adapter = DeepSeekAdapter(Settings(_env_file=None), client=fake_client)
    res = await adapter.generate(
        [{"role": "user", "content": "Tìm bàn phím", "reasoning_content": "prior-thought"}]
    )

    assert all("reasoning_content" not in m for m in captured_messages)
    assert res.text == "Đã tìm thấy sản phẩm"
    assert len(res.tool_calls) == 1
    assert "reasoning_content" not in res.tool_calls[0].arguments
    assert res.tool_calls[0].arguments["query"] == "bàn phím"


@pytest.mark.asyncio
async def test_gemini_json_text_fallback_when_parsed_is_none() -> None:
    class _FakeModels:
        async def generate_content(self, **kwargs):  # type: ignore[no-untyped-def]
            schema_name = kwargs["config"].response_schema.__name__
            if schema_name == "_GeminiRouteSchema":
                return SimpleNamespace(
                    parsed=None,
                    text=json.dumps(
                        {
                            "intent": "finance_summary",
                            "target_agents": ["finance"],
                            "requires_clarification": False,
                            "clarification_question_vi": None,
                            "budget_vnd": None,
                            "confidence": 0.91,
                        }
                    ),
                )
            return SimpleNamespace(
                parsed=None,
                text=json.dumps(
                    {
                        "grounded": True,
                        "unsupported_claims": [],
                        "suggested_action": "pass",
                        "reason_vi": "Đủ bằng chứng",
                        "score": 0.95,
                    }
                ),
            )

    fake_client = SimpleNamespace(aio=SimpleNamespace(models=_FakeModels()))
    cfg = Settings(GEMINI_MAX_RETRIES=0, _env_file=None)
    router = GeminiDecisionRouter(cfg, client=fake_client)
    route = await router.route_intent("Kiểm tra ngân sách")
    assert route.intent == "finance_summary"
    assert route.target_agents == ["finance"]

    judge = GeminiJudgeAdapter(cfg, client=fake_client)
    verdict = await judge.evaluate_grounding(
        question="Ngân sách?",
        draft_answer="Còn 2.300.000đ [ev-1].",
        evidence_snippets=["available=2300000"],
    )
    assert verdict.grounded is True
    assert verdict.suggested_action == "pass"


@pytest.mark.asyncio
async def test_gemini_raises_provider_error_on_invalid_schema_response() -> None:
    class _BrokenModels:
        async def generate_content(self, **kwargs):  # type: ignore[no-untyped-def]
            return SimpleNamespace(parsed=None, text="{not-json")

    fake_client = SimpleNamespace(aio=SimpleNamespace(models=_BrokenModels()))
    cfg = Settings(GEMINI_MAX_RETRIES=0, _env_file=None)
    router = GeminiDecisionRouter(cfg, client=fake_client)
    with pytest.raises(ProviderError, match="Gemini routing failed"):
        await router.route_intent("Mua bàn phím")


@pytest.mark.asyncio
async def test_degraded_factory_behavior_when_keys_missing() -> None:
    cfg_real_no_keys = Settings(
        AI_PROVIDER_MODE="real",
        DEEPSEEK_API_KEY="",
        GEMINI_API_KEY="",
        _env_file=None,
    )
    strict_bundle = create_llm_bundle(cfg_real_no_keys, allow_degraded_fallback=False)
    with pytest.raises(ProviderError):
        await strict_bundle.generator.generate([{"role": "user", "content": "Xin chào"}])

    degraded_bundle = create_llm_bundle(cfg_real_no_keys, allow_degraded_fallback=True)
    gen = await degraded_bundle.generator.generate([{"role": "user", "content": "Xin chào"}])
    assert gen.provider_mode == "degraded"
    assert gen.degraded_reason == "fallback_to_mock:ProviderError"


@pytest.mark.asyncio
async def test_ai_provider_mode_live_alias_normalizes_to_real() -> None:
    cfg = Settings(AI_PROVIDER_MODE="live", DEEPSEEK_API_KEY="", GEMINI_API_KEY="", _env_file=None)
    assert cfg.AI_PROVIDER_MODE == "real"
    bundle = create_llm_bundle(cfg, allow_degraded_fallback=True)
    assert bundle.provider_mode == "real"
    gen = await bundle.generator.generate([{"role": "user", "content": "Xin chào"}])
    assert gen.provider_mode == "degraded"
