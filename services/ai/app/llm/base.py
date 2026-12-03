"""Clean LLM, router, embedding, and evaluation judge adapter interfaces."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Literal

from pydantic import BaseModel, Field

ProviderMode = Literal["mock", "real", "degraded"]


class ToolCallSpec(BaseModel):
    id: str
    name: str
    arguments: dict[str, Any] = Field(default_factory=dict)


class TextGenerationResult(BaseModel):
    text: str
    tool_calls: list[ToolCallSpec] = Field(default_factory=list)
    model_id: str
    provider_mode: ProviderMode
    prompt_tokens: int = Field(default=0, ge=0)
    completion_tokens: int = Field(default=0, ge=0)
    finish_reason: str = "stop"
    degraded_reason: str | None = None


class DecisionRouteResult(BaseModel):
    intent: Literal[
        "shopping",
        "personal_task",
        "sales_quote",
        "finance_summary",
        "payment_checkout",
        "knowledge_qa",
        "clarify",
    ]
    target_agents: list[
        Literal["shopping", "personal", "sales", "finance", "payment"]
    ] = Field(default_factory=list)
    requires_clarification: bool = False
    clarification_question_vi: str | None = None
    budget_vnd: int | None = Field(default=None, ge=0)
    confidence: float = Field(default=0.8, ge=0.0, le=1.0)
    model_id: str
    provider_mode: ProviderMode
    degraded_reason: str | None = None


class EmbeddingResult(BaseModel):
    vectors: list[list[float]]
    dimensions: int = Field(ge=1)
    model_id: str
    provider_mode: ProviderMode
    degraded_reason: str | None = None


class JudgeVerdict(BaseModel):
    grounded: bool
    unsupported_claims: list[str] = Field(default_factory=list)
    suggested_action: Literal["pass", "repair", "abstain"]
    reason_vi: str
    score: float = Field(ge=0.0, le=1.0)
    model_id: str
    provider_mode: ProviderMode
    degraded_reason: str | None = None


class TextGenerationAdapter(ABC):
    """Interface for conversational/tool-calling text generation (DeepSeek / Mock)."""

    @abstractmethod
    async def generate(
        self,
        messages: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]] | None = None,
        json_mode: bool = False,
        max_tokens: int | None = None,
        temperature: float = 0.2,
    ) -> TextGenerationResult:
        """Generate assistant text and/or structured tool calls."""


class DecisionRouterAdapter(ABC):
    """Interface for structured multi-agent intent routing (Gemini / Mock)."""

    @abstractmethod
    async def route_intent(
        self,
        user_message: str,
        *,
        context_summary: str = "",
        locale: str = "vi-VN",
    ) -> DecisionRouteResult:
        """Classify user intent and target domain agents."""


class EmbeddingAdapter(ABC):
    """Interface for dense text embeddings (Gemini / Mock)."""

    @property
    def embedding_revision(self) -> str | None:
        return None

    @abstractmethod
    async def embed_texts(self, texts: list[str]) -> EmbeddingResult:
        """Return fixed-dimension normalized embedding vectors for each input text."""


class JudgeAdapter(ABC):
    """Interface for groundedness / hallucination verification (Gemini / Mock)."""

    @abstractmethod
    async def evaluate_grounding(
        self,
        *,
        question: str,
        draft_answer: str,
        evidence_snippets: list[str],
    ) -> JudgeVerdict:
        """Verify whether draft_answer is grounded in evidence_snippets."""
