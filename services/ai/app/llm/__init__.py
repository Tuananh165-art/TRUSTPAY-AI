"""LLM adapters package for TrustPay AI."""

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
    ToolCallSpec,
)
from app.llm.deepseek import DeepSeekAdapter, strip_reasoning_content
from app.llm.factory import LLMBundle, create_llm_bundle
from app.llm.gemini import (
    GeminiDecisionRouter,
    GeminiEmbeddingAdapter,
    GeminiJudgeAdapter,
)
from app.llm.mock_providers import MockLLMProvider, deterministic_hash_embedding

__all__ = [
    "DecisionRouteResult",
    "DecisionRouterAdapter",
    "DeepSeekAdapter",
    "EmbeddingAdapter",
    "EmbeddingResult",
    "GeminiDecisionRouter",
    "GeminiEmbeddingAdapter",
    "GeminiJudgeAdapter",
    "JudgeAdapter",
    "JudgeVerdict",
    "LLMBundle",
    "MockLLMProvider",
    "ProviderMode",
    "TextGenerationAdapter",
    "TextGenerationResult",
    "ToolCallSpec",
    "create_llm_bundle",
    "deterministic_hash_embedding",
    "strip_reasoning_content",
]
