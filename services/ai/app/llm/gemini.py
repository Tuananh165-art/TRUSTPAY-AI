"""Gemini adapters (google-genai SDK) for structured routing, grounding judge, and 768-dim embeddings."""

from __future__ import annotations

import asyncio
import json
import math
from typing import Any, Literal

from google import genai
from google.genai import types
from pydantic import BaseModel, Field

from app.core.config import Settings, get_settings
from app.core.errors import ProviderError
from app.core.redaction import redact_string
from app.core.telemetry import get_logger, get_telemetry_collector
from app.llm.base import (
    DecisionRouteResult,
    DecisionRouterAdapter,
    EmbeddingAdapter,
    EmbeddingResult,
    JudgeAdapter,
    JudgeVerdict,
)

_LOGGER = get_logger("trustpay.ai.llm.gemini")


class _GeminiRouteSchema(BaseModel):
    intent: Literal[
        "shopping",
        "personal_task",
        "sales_quote",
        "finance_summary",
        "payment_checkout",
        "knowledge_qa",
        "clarify",
    ]
    target_agents: list[Literal["shopping", "personal", "sales", "finance", "payment"]]
    requires_clarification: bool
    clarification_question_vi: str | None = None
    budget_vnd: int | None = None
    confidence: float = Field(ge=0.0, le=1.0)


class _GeminiJudgeSchema(BaseModel):
    grounded: bool
    unsupported_claims: list[str]
    suggested_action: Literal["pass", "repair", "abstain"]
    reason_vi: str
    score: float = Field(ge=0.0, le=1.0)


def _l2_normalize(vec: list[float]) -> list[float]:
    norm = math.sqrt(sum(v * v for v in vec))
    if norm <= 1e-12:
        return vec
    return [v / norm for v in vec]


def _get_gemini_client(settings: Settings, injected_client: Any | None) -> Any:
    if injected_client is not None:
        return injected_client
    api_key = settings.GEMINI_API_KEY.strip()
    if not api_key:
        raise ProviderError("GEMINI_API_KEY is not configured", code="GEMINI_KEY_MISSING")
    return genai.Client(api_key=api_key)


class GeminiDecisionRouter(DecisionRouterAdapter):
    """Structured intent & multi-agent router using Gemini response_schema."""

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        client: Any | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._client = client

    async def route_intent(
        self,
        user_message: str,
        *,
        context_summary: str = "",
        locale: str = "vi-VN",
    ) -> DecisionRouteResult:
        collector = get_telemetry_collector()
        prompt = (
            f"Locale: {locale}\n"
            f"Context summary: {context_summary}\n"
            f"User message: {user_message}\n"
            "Route the request to the appropriate TrustPay AI domain agents and extract integer VND budget if stated."
        )
        with collector.measure(
            "gemini_route",
            logger=_LOGGER,
            metadata={"model": self._settings.GEMINI_DECISION_MODEL},
        ):
            client = _get_gemini_client(self._settings, self._client)
            last_exc: Exception | None = None
            for attempt in range(self._settings.GEMINI_MAX_RETRIES + 1):
                try:
                    resp = await asyncio.wait_for(
                        client.aio.models.generate_content(
                            model=self._settings.GEMINI_DECISION_MODEL,
                            contents=prompt,
                            config=types.GenerateContentConfig(
                                temperature=0.1,
                                response_mime_type="application/json",
                                response_schema=_GeminiRouteSchema,
                            ),
                        ),
                        timeout=self._settings.GEMINI_TIMEOUT_SECONDS,
                    )
                    parsed = getattr(resp, "parsed", None)
                    if parsed is not None:
                        data = (
                            parsed.model_dump()
                            if isinstance(parsed, BaseModel)
                            else dict(parsed)
                        )
                    else:
                        data = json.loads(getattr(resp, "text", "") or "{}")
                    validated = _GeminiRouteSchema.model_validate(data)
                    return DecisionRouteResult(
                        **validated.model_dump(),
                        model_id=self._settings.GEMINI_DECISION_MODEL,
                        provider_mode="real",
                    )
                except ProviderError:
                    raise
                except Exception as exc:
                    last_exc = exc
                    if attempt < self._settings.GEMINI_MAX_RETRIES:
                        await asyncio.sleep(0.2 * (attempt + 1))
            raise ProviderError(
                f"Gemini routing failed: {redact_string(type(last_exc).__name__ if last_exc else 'unknown')}",
                code="GEMINI_ROUTE_ERROR",
            ) from last_exc


class GeminiJudgeAdapter(JudgeAdapter):
    """Structured groundedness evaluator using Gemini response_schema."""

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        client: Any | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._client = client

    async def evaluate_grounding(
        self,
        *,
        question: str,
        draft_answer: str,
        evidence_snippets: list[str],
    ) -> JudgeVerdict:
        collector = get_telemetry_collector()
        ev_block = "\n".join(f"- {s}" for s in evidence_snippets) or "(no evidence)"
        prompt = (
            f"Question: {question}\n"
            f"Draft answer: {draft_answer}\n"
            f"Evidence:\n{ev_block}\n"
            "Verify whether every factual claim and number in Draft answer is strictly supported by Evidence."
        )
        with collector.measure(
            "gemini_judge",
            logger=_LOGGER,
            metadata={"model": self._settings.GEMINI_EVAL_MODEL},
        ):
            client = _get_gemini_client(self._settings, self._client)
            last_exc: Exception | None = None
            for attempt in range(self._settings.GEMINI_MAX_RETRIES + 1):
                try:
                    resp = await asyncio.wait_for(
                        client.aio.models.generate_content(
                            model=self._settings.GEMINI_EVAL_MODEL,
                            contents=prompt,
                            config=types.GenerateContentConfig(
                                temperature=0.0,
                                response_mime_type="application/json",
                                response_schema=_GeminiJudgeSchema,
                            ),
                        ),
                        timeout=self._settings.GEMINI_TIMEOUT_SECONDS,
                    )
                    parsed = getattr(resp, "parsed", None)
                    if parsed is not None:
                        data = (
                            parsed.model_dump()
                            if isinstance(parsed, BaseModel)
                            else dict(parsed)
                        )
                    else:
                        data = json.loads(getattr(resp, "text", "") or "{}")
                    validated = _GeminiJudgeSchema.model_validate(data)
                    return JudgeVerdict(
                        **validated.model_dump(),
                        model_id=self._settings.GEMINI_EVAL_MODEL,
                        provider_mode="real",
                    )
                except ProviderError:
                    raise
                except Exception as exc:
                    last_exc = exc
                    if attempt < self._settings.GEMINI_MAX_RETRIES:
                        await asyncio.sleep(0.2 * (attempt + 1))
            raise ProviderError(
                f"Gemini judge failed: {redact_string(type(last_exc).__name__ if last_exc else 'unknown')}",
                code="GEMINI_JUDGE_ERROR",
            ) from last_exc


class GeminiEmbeddingAdapter(EmbeddingAdapter):
    """Gemini embedding adapter (`gemini-embedding-001`, 768-dim) with batching and retry."""

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        client: Any | None = None,
        batch_size: int = 32,
    ) -> None:
        self._settings = settings or get_settings()
        self._client = client
        self._batch_size = max(1, batch_size)

    @property
    def embedding_revision(self) -> str:
        return f"real:{self._settings.GEMINI_EMBEDDING_MODEL}"

    async def embed_texts(self, texts: list[str]) -> EmbeddingResult:
        if not texts:
            return EmbeddingResult(
                vectors=[],
                dimensions=self._settings.EMBEDDING_DIM,
                model_id=self._settings.GEMINI_EMBEDDING_MODEL,
                provider_mode="real",
            )

        collector = get_telemetry_collector()
        dim = self._settings.EMBEDDING_DIM
        with collector.measure(
            "gemini_embed",
            logger=_LOGGER,
            metadata={"model": self._settings.GEMINI_EMBEDDING_MODEL, "count": len(texts)},
        ):
            client = _get_gemini_client(self._settings, self._client)
            all_vectors: list[list[float]] = []

            for i in range(0, len(texts), self._batch_size):
                batch = texts[i : i + self._batch_size]
                last_exc: Exception | None = None
                batch_vectors: list[list[float]] | None = None
                for attempt in range(self._settings.GEMINI_MAX_RETRIES + 1):
                    try:
                        resp = await asyncio.wait_for(
                            client.aio.models.embed_content(
                                model=self._settings.GEMINI_EMBEDDING_MODEL,
                                contents=(
                                    [types.Content(parts=[types.Part(text=text)]) for text in batch]
                                    if self._settings.GEMINI_EMBEDDING_MODEL.startswith("gemini-embedding-2")
                                    else batch
                                ),
                                config=types.EmbedContentConfig(
                                    output_dimensionality=dim,
                                ),
                            ),
                            timeout=self._settings.GEMINI_TIMEOUT_SECONDS,
                        )
                        embeddings = getattr(resp, "embeddings", None) or []
                        if len(embeddings) != len(batch):
                            raise ProviderError(
                                "Embedding count mismatch from Gemini",
                                code="GEMINI_EMBED_MISMATCH",
                            )
                        raw_vectors = [[float(x) for x in getattr(emb, "values", [])] for emb in embeddings]
                        if any(
                            len(vector) != dim or not all(math.isfinite(value) for value in vector)
                            or not any(value != 0 for value in vector)
                            for vector in raw_vectors
                        ):
                            raise ProviderError("Invalid Gemini embedding vector", code="GEMINI_EMBED_INVALID")
                        batch_vectors = [_l2_normalize(vector) for vector in raw_vectors]
                        break
                    except ProviderError:
                        raise
                    except Exception as exc:
                        last_exc = exc
                        if attempt < self._settings.GEMINI_MAX_RETRIES:
                            await asyncio.sleep(0.2 * (attempt + 1))

                if batch_vectors is None:
                    raise ProviderError(
                        f"Gemini embedding failed: {redact_string(type(last_exc).__name__ if last_exc else 'unknown')}",
                        code="GEMINI_EMBED_ERROR",
                    ) from last_exc
                all_vectors.extend(batch_vectors)

            return EmbeddingResult(
                vectors=all_vectors,
                dimensions=dim,
                model_id=self._settings.GEMINI_EMBEDDING_MODEL,
                provider_mode="real",
            )
