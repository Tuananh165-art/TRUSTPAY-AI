"""Factory wiring mock vs real LLM adapters with clean DEGRADED fallback (US15)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.core.config import Settings, get_settings
from app.core.telemetry import get_logger, log_event
from app.llm.base import (
    DecisionRouteResult,
    DecisionRouterAdapter,
    EmbeddingAdapter,
    EmbeddingResult,
    JudgeAdapter,
    JudgeVerdict,
    ProviderMode,
    TextGenerationAdapter,
    TextGenerationResult,
)
from app.llm.deepseek import DeepSeekAdapter
from app.llm.gemini import (
    GeminiDecisionRouter,
    GeminiEmbeddingAdapter,
    GeminiJudgeAdapter,
)
from app.llm.mock_providers import MockLLMProvider
from app.llm.typesafe import TypeSafeDecisionAdapter

_LOGGER = get_logger("trustpay.ai.llm.factory")


class _DegradedTextAdapter(TextGenerationAdapter):
    def __init__(self, primary: TextGenerationAdapter, fallback: MockLLMProvider) -> None:
        self._primary = primary
        self._fallback = fallback

    async def generate(
        self,
        messages: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]] | None = None,
        json_mode: bool = False,
        max_tokens: int | None = None,
        temperature: float = 0.2,
    ) -> TextGenerationResult:
        try:
            return await self._primary.generate(
                messages,
                tools=tools,
                json_mode=json_mode,
                max_tokens=max_tokens,
                temperature=temperature,
            )
        except Exception as exc:
            reason = f"fallback_to_mock:{type(exc).__name__}"
            log_event(_LOGGER, 30, "llm_degraded_generate", reason=reason)
            res = await self._fallback.generate(
                messages,
                tools=tools,
                json_mode=json_mode,
                max_tokens=max_tokens,
                temperature=temperature,
            )
            return res.model_copy(update={"provider_mode": "degraded", "degraded_reason": reason})


class _DegradedRouterAdapter(DecisionRouterAdapter):
    def __init__(self, primary: DecisionRouterAdapter, fallback: MockLLMProvider) -> None:
        self._primary = primary
        self._fallback = fallback

    async def route_intent(
        self,
        user_message: str,
        *,
        context_summary: str = "",
        locale: str = "vi-VN",
    ) -> DecisionRouteResult:
        try:
            return await self._primary.route_intent(
                user_message, context_summary=context_summary, locale=locale
            )
        except Exception as exc:
            reason = f"fallback_to_mock:{type(exc).__name__}"
            log_event(_LOGGER, 30, "llm_degraded_route", reason=reason)
            res = await self._fallback.route_intent(
                user_message, context_summary=context_summary, locale=locale
            )
            return res.model_copy(update={"provider_mode": "degraded", "degraded_reason": reason})


class _DegradedEmbeddingAdapter(EmbeddingAdapter):
    def __init__(self, primary: EmbeddingAdapter, fallback: MockLLMProvider) -> None:
        self._primary = primary
        self._fallback = fallback

    async def embed_texts(self, texts: list[str]) -> EmbeddingResult:
        try:
            return await self._primary.embed_texts(texts)
        except Exception as exc:
            reason = f"fallback_to_mock:{type(exc).__name__}"
            log_event(_LOGGER, 30, "llm_degraded_embed", reason=reason)
            res = await self._fallback.embed_texts(texts)
            return res.model_copy(update={"provider_mode": "degraded", "degraded_reason": reason})


class _DegradedJudgeAdapter(JudgeAdapter):
    def __init__(self, primary: JudgeAdapter, fallback: MockLLMProvider) -> None:
        self._primary = primary
        self._fallback = fallback

    async def evaluate_grounding(
        self,
        *,
        question: str,
        draft_answer: str,
        evidence_snippets: list[str],
    ) -> JudgeVerdict:
        try:
            return await self._primary.evaluate_grounding(
                question=question,
                draft_answer=draft_answer,
                evidence_snippets=evidence_snippets,
            )
        except Exception as exc:
            reason = f"fallback_to_mock:{type(exc).__name__}"
            log_event(_LOGGER, 30, "llm_degraded_judge", reason=reason)
            res = await self._fallback.evaluate_grounding(
                question=question,
                draft_answer=draft_answer,
                evidence_snippets=evidence_snippets,
            )
            return res.model_copy(update={"provider_mode": "degraded", "degraded_reason": reason})


class _JevShoppingRouter(DecisionRouterAdapter):
    def __init__(self, primary: DecisionRouterAdapter, jev: TypeSafeDecisionAdapter) -> None:
        self._primary = primary
        self._jev = jev

    async def route_intent(
        self,
        user_message: str,
        *,
        context_summary: str = "",
        locale: str = "vi-VN",
    ) -> DecisionRouteResult:
        routed = await self._primary.route_intent(
            user_message, context_summary=context_summary, locale=locale
        )
        try:
            choice = await self._jev.classify(user_message)
        except Exception as exc:
            log_event(_LOGGER, 30, "typesafe_chat_routing_unavailable", error_type=type(exc).__name__)
            return routed
        if choice.choice != "shopping" or choice.confidence < 0.85:
            return routed
        targets = list(dict.fromkeys([*routed.target_agents, "shopping"]))
        return routed.model_copy(update={
            "intent": "shopping" if routed.intent == "clarify" else routed.intent,
            "target_agents": targets,
            "model_id": f"{routed.model_id}+{choice.model_id}",
        })


@dataclass(frozen=True)
class LLMBundle:
    generator: TextGenerationAdapter
    router: DecisionRouterAdapter
    embedder: EmbeddingAdapter
    judge: JudgeAdapter
    provider_mode: ProviderMode


def create_llm_bundle(
    settings: Settings | None = None,
    *,
    allow_degraded_fallback: bool = True,
) -> LLMBundle:
    """Create the configured LLM adapter bundle.

    In `AI_PROVIDER_MODE=mock`, returns 100% offline deterministic `MockLLMProvider`.
    In `AI_PROVIDER_MODE=real`, wires DeepSeek + Gemini and degrades cleanly to mock on failure
    when `allow_degraded_fallback=True` (US15).
    """
    cfg = settings or get_settings()
    mock = MockLLMProvider(embedding_dim=cfg.EMBEDDING_DIM)

    if cfg.AI_PROVIDER_MODE == "mock":
        return LLMBundle(
            generator=mock,
            router=mock,
            embedder=mock,
            judge=mock,
            provider_mode="mock",
        )

    deepseek = DeepSeekAdapter(cfg)
    gemini_router = GeminiDecisionRouter(cfg)
    router: DecisionRouterAdapter = gemini_router
    if cfg.ENABLE_TYPESAFE_CHAT_ROUTING:
        router = _JevShoppingRouter(gemini_router, TypeSafeDecisionAdapter(cfg))
    gemini_embed = GeminiEmbeddingAdapter(cfg)
    gemini_judge = GeminiJudgeAdapter(cfg)

    if not allow_degraded_fallback:
        return LLMBundle(
            generator=deepseek,
            router=router,
            embedder=gemini_embed,
            judge=gemini_judge,
            provider_mode="real",
        )

    return LLMBundle(
        generator=_DegradedTextAdapter(deepseek, mock),
        router=_DegradedRouterAdapter(router, mock),
        embedder=_DegradedEmbeddingAdapter(gemini_embed, mock),
        judge=_DegradedJudgeAdapter(gemini_judge, mock),
        provider_mode="real",
    )
