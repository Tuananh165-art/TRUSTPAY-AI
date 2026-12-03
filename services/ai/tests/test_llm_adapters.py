"""Tests for DeepSeek reasoning_content stripping, Gemini schema fallback, and DEGRADED mode."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from app.core.config import Settings
from app.core.errors import ProviderError
from app.llm.deepseek import DeepSeekAdapter, strip_reasoning_content
from app.llm.base import DecisionRouteResult
from app.llm.factory import _JevShoppingRouter, create_llm_bundle
import app.llm.factory as llm_factory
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
async def test_typesafe_synthetic_choice_is_bounded_validated_and_private() -> None:
    import httpx
    from app.llm.typesafe import TypeSafeDecisionAdapter
    requests = []
    def handle(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        requests.append(payload)
        assert request.headers["authorization"] == "Bearer synthetic-key"
        return httpx.Response(200, json={"model": "jev-fixture", "answers": {
            "intent": {"type": "choice", "choice": "shopping", "confidence": 0.8,
                       "probabilities": {"shopping": 0.8, "other": 0.2}}
        }})
    cfg = Settings(TYPESAFE_API_KEY="synthetic-key", TYPESAFE_BASE_URL="https://api.typesafe.ai", _env_file=None)
    adapter = TypeSafeDecisionAdapter(cfg, transport=httpx.MockTransport(handle))
    result = await adapter.classify("synthetic email user@example.com " + "x" * 4000)
    assert result.choice == "shopping"
    assert result.provider_mode == "real"
    assert len(requests[0]["state"]) <= 1000
    assert "user@example.com" not in requests[0]["state"]
    assert "payment" not in requests[0]["questions"]["intent"]["criteria"]


@pytest.mark.asyncio
@pytest.mark.parametrize("answer", [
    {"type": "choice", "choice": "shopping", "confidence": 0.8, "probabilities": {"shopping": 0.1, "other": 0.9}},
    {"type": "choice", "choice": "shopping", "confidence": float("nan"), "probabilities": {"shopping": 0.8, "other": 0.2}},
    {"type": "choice", "choice": "payment", "confidence": 0.8, "probabilities": {"shopping": 0.8, "other": 0.2}},
])
async def test_typesafe_rejects_invalid_choice(answer) -> None:
    import httpx
    from app.llm.typesafe import TypeSafeDecisionAdapter
    cfg = Settings(TYPESAFE_API_KEY="synthetic-key", _env_file=None)
    adapter = TypeSafeDecisionAdapter(cfg, transport=httpx.MockTransport(
        lambda _: httpx.Response(200, json={"model": "jev-fixture", "answers": {"intent": answer}})))
    with pytest.raises(Exception) as error:
        await adapter.classify("synthetic")
    assert getattr(error.value, "code", None) == "TYPESAFE_ERROR"


@pytest.mark.asyncio
async def test_jev_chat_route_adds_only_high_confidence_read_only_shopping() -> None:
    routed = DecisionRouteResult(
        intent="knowledge_qa", target_agents=[], model_id="gemini-fixture", provider_mode="real"
    )

    class Router:
        async def route_intent(self, *_args, **_kwargs):
            return routed

    class Jev:
        async def classify(self, _text):
            return SimpleNamespace(choice="shopping", confidence=0.91, model_id="jev-fixture")

    result = await _JevShoppingRouter(Router(), Jev()).route_intent("synthetic product query")
    assert result.intent == "knowledge_qa"
    assert result.target_agents == ["shopping"]
    assert result.model_id == "gemini-fixture+jev-fixture"


@pytest.mark.asyncio
async def test_jev_opt_in_is_wired_through_the_chat_llm_bundle(monkeypatch) -> None:
    routed = DecisionRouteResult(
        intent="knowledge_qa", target_agents=[], model_id="gemini-fixture", provider_mode="real"
    )
    jev_calls = []

    class Router:
        async def route_intent(self, *_args, **_kwargs):
            return routed

    class Jev:
        async def classify(self, text):
            jev_calls.append(text)
            return SimpleNamespace(choice="shopping", confidence=0.91, model_id="jev-fixture")

    monkeypatch.setattr(llm_factory, "GeminiDecisionRouter", lambda _cfg: Router())
    monkeypatch.setattr(llm_factory, "TypeSafeDecisionAdapter", lambda _cfg: Jev())
    monkeypatch.setattr(llm_factory, "DeepSeekAdapter", lambda _cfg: object())
    monkeypatch.setattr(llm_factory, "GeminiEmbeddingAdapter", lambda _cfg: object())
    monkeypatch.setattr(llm_factory, "GeminiJudgeAdapter", lambda _cfg: object())

    bundle = create_llm_bundle(Settings(
        AI_PROVIDER_MODE="real", ENABLE_TYPESAFE_CHAT_ROUTING=True, _env_file=None
    ))
    result = await bundle.router.route_intent("synthetic product query")

    assert jev_calls == ["synthetic product query"]
    assert result.target_agents == ["shopping"]
    assert result.model_id == "gemini-fixture+jev-fixture"


@pytest.mark.asyncio
async def test_jev_chat_route_falls_back_to_primary_for_low_confidence_or_failure() -> None:
    routed = DecisionRouteResult(
        intent="finance_summary", target_agents=["finance"], model_id="gemini-fixture", provider_mode="real"
    )

    class Router:
        async def route_intent(self, *_args, **_kwargs):
            return routed

    class LowConfidenceJev:
        async def classify(self, _text):
            return SimpleNamespace(choice="shopping", confidence=0.84, model_id="jev-fixture")

    class FailedJev:
        async def classify(self, _text):
            raise ProviderError("fixture failure", code="TYPESAFE_ERROR")

    assert await _JevShoppingRouter(Router(), LowConfidenceJev()).route_intent("query") == routed
    assert await _JevShoppingRouter(Router(), FailedJev()).route_intent("query") == routed


@pytest.mark.asyncio
async def test_gemini_embedding_2_preserves_vector_per_input() -> None:
    from app.llm.gemini import GeminiEmbeddingAdapter

    class FakeModels:
        async def embed_content(self, **kwargs):
            contents = kwargs["contents"]
            if all(isinstance(item, str) for item in contents):
                return SimpleNamespace(embeddings=[SimpleNamespace(values=[1.0] * 768)])
            return SimpleNamespace(embeddings=[
                SimpleNamespace(values=[1.0 if dimension == index else 0.0 for dimension in range(768)])
                for index, item in enumerate(contents)
                if item.parts and item.parts[0].text
            ])

    adapter = GeminiEmbeddingAdapter(
        Settings(GEMINI_EMBEDDING_MODEL="gemini-embedding-2", GEMINI_MAX_RETRIES=0, _env_file=None),
        client=SimpleNamespace(aio=SimpleNamespace(models=FakeModels())),
    )
    result = await adapter.embed_texts(["synthetic alpha", "synthetic beta"])
    assert len(result.vectors) == 2
    assert all(len(vector) == 768 for vector in result.vectors)
    assert result.vectors[0] != result.vectors[1]


@pytest.mark.asyncio
@pytest.mark.parametrize("values", [[0.1] * 767, [float('nan')] * 768, [0.0] * 768])
async def test_gemini_rejects_invalid_embedding_vector(values: list[float]) -> None:
    from app.llm.gemini import GeminiEmbeddingAdapter
    class FakeModels:
        async def embed_content(self, **kwargs):
            return SimpleNamespace(embeddings=[SimpleNamespace(values=values)])
    adapter = GeminiEmbeddingAdapter(Settings(GEMINI_MAX_RETRIES=0, _env_file=None),
        client=SimpleNamespace(aio=SimpleNamespace(models=FakeModels())))
    with pytest.raises(Exception) as error:
        await adapter.embed_texts(["synthetic"])
    assert getattr(error.value, "code", None) == "GEMINI_EMBED_INVALID"


@pytest.mark.asyncio
async def test_deepseek_non_thinking_round_trip_redacts_reasoning() -> None:
    requests: list[dict] = []
    first_tool_call = SimpleNamespace(
        id="call-1",
        function=SimpleNamespace(name="lookup", arguments='{"query":"keyboard"}'),
    )
    second_message = SimpleNamespace(content="Done", reasoning_content="must be removed", tool_calls=[])
    responses = [
        SimpleNamespace(
            model="deepseek-chat",
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(content="", tool_calls=[first_tool_call]),
                    finish_reason="tool_calls",
                )
            ],
            usage=None,
        ),
        SimpleNamespace(
            model="deepseek-chat",
            choices=[SimpleNamespace(message=second_message, finish_reason="stop")],
            usage=None,
        ),
    ]

    class _FakeCompletions:
        async def create(self, **kwargs):  # type: ignore[no-untyped-def]
            requests.append(kwargs)
            return responses.pop(0)

    adapter = DeepSeekAdapter(
        Settings(_env_file=None),
        client=SimpleNamespace(chat=SimpleNamespace(completions=_FakeCompletions())),
    )
    tools = [
        {
            "type": "function",
            "function": {
                "name": "lookup",
                "parameters": {"type": "object", "properties": {"query": {"type": "string"}}},
            },
        }
    ]
    first = await adapter.generate([{"role": "user", "content": "Find a keyboard"}], tools=tools)
    second = await adapter.generate(
        [
            {"role": "user", "content": "Find a keyboard"},
            {"role": "assistant", "reasoning_content": "private thought", "tool_calls": []},
            {"role": "tool", "tool_call_id": "call-1", "content": "keyboard result"},
        ],
        tools=tools,
    )

    assert first.tool_calls[0].name == "lookup"
    assert first.tool_calls[0].arguments == {"query": "keyboard"}
    assert second.text == "Done"
    assert all(request["extra_body"] == {"thinking": {"type": "disabled"}} for request in requests)
    assert "reasoning_content" not in json.dumps(requests[1]["messages"])
    assert not hasattr(second_message, "reasoning_content")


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
import importlib.util
from pathlib import Path

from app.core.config import Settings


def _load_provider_smoke():
    path = Path(__file__).resolve().parents[3] / "scripts" / "smoke" / "providers.py"
    spec = importlib.util.spec_from_file_location("trustpay_provider_smoke", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_provider_smoke_never_prints_secrets_or_counts_degraded_as_pass(monkeypatch, capsys):
    smoke = _load_provider_smoke()
    secret = "sk-provider-smoke-secret"
    settings = Settings(_env_file=None, AI_PROVIDER_MODE="real", DEEPSEEK_API_KEY=secret)
    calls = []

    async def probe(provider, _settings):
        calls.append(provider)
        return "degraded"

    monkeypatch.setenv("TRUSTPAY_RUN_PROVIDER_SMOKE", "1")
    monkeypatch.setattr(smoke, "_probe", probe)
    assert smoke.main(["--provider", "deepseek"], settings=settings) == 1
    assert capsys.readouterr().out == "FAIL:deepseek\n"

    async def failing_probe(_provider, _settings):
        raise RuntimeError(f"{secret} synthetic prompt")

    monkeypatch.setattr(smoke, "_probe", failing_probe)
    assert smoke.main(["--provider", "deepseek"], settings=settings) == 1
    output = capsys.readouterr().out
    assert output == "FAIL:deepseek\n"
    assert secret not in output and "synthetic prompt" not in output

    monkeypatch.delenv("TRUSTPAY_RUN_PROVIDER_SMOKE")
    assert smoke.main(["--provider", "deepseek"], settings=settings) == 2
    assert capsys.readouterr().out == "BLOCKED:deepseek\n"
    monkeypatch.setenv("TRUSTPAY_RUN_PROVIDER_SMOKE", "1")
    mock_settings = Settings(_env_file=None, AI_PROVIDER_MODE="mock", DEEPSEEK_API_KEY=secret)
    assert smoke.main(["--provider", "deepseek"], settings=mock_settings) == 2
    assert capsys.readouterr().out == "BLOCKED:deepseek\n"
    assert calls == ["deepseek"]

    async def live_probe(_provider, _settings):
        return "real"

    monkeypatch.setattr(smoke, "_probe", live_probe)
    assert smoke.main(["--provider", "deepseek"], settings=settings) == 0
    assert capsys.readouterr().out == "PASS:deepseek\n"
