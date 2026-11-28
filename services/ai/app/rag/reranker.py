"""Configurable Vietnamese-aware reranker (deterministic lexical+cosine, Gemini relevance, optional cross-encoder).

Never claims rerank scores are calibrated confidence probabilities.
"""

from __future__ import annotations

import asyncio
import json
import re
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.core.config import Settings, get_settings
from app.core.telemetry import get_logger, log_event
from app.rag.ingestion import normalize_unicode_nfc, strip_vi_accents
from app.storage.base import KnowledgeSearchHit

_LOGGER = get_logger("trustpay.ai.rag.reranker")

RerankMode = Literal["auto", "lexical_cosine", "gemini", "cross_encoder"]

_WORD_RE = re.compile(r"[\w-]+", re.UNICODE)
_SKU_OR_NUM_RE = re.compile(
    r"\b(?:[A-Z]{2,}-[A-Z0-9-]+|\d{1,3}(?:[.,]\d{3})+|\d{4,})\b"
)


def _tokenize_list(text: str, *, unaccented: bool = False) -> list[str]:
    src = strip_vi_accents(text) if unaccented else normalize_unicode_nfc(text)
    return [tok for tok in _WORD_RE.findall(src.lower()) if tok]


def _bigrams(tokens: list[str]) -> set[tuple[str, str]]:
    if len(tokens) < 2:
        return set()
    return {(tokens[i], tokens[i + 1]) for i in range(len(tokens) - 1)}


class RerankedHit(BaseModel):
    """Search hit paired with an uncalibrated heuristic/model rerank score."""

    hit: KnowledgeSearchHit
    rerank_score: float
    rerank_mode_used: str
    score_calibrated: Literal[False] = False


class _GeminiScoreItem(BaseModel):
    chunk_id: str
    relevance_score: float = Field(ge=0.0, le=1.0)


class _GeminiRerankPayload(BaseModel):
    scores: list[_GeminiScoreItem]


class Reranker:
    """Reranks top-N RRF hits cleanly offline or with optional Gemini / local cross-encoder."""

    def __init__(
        self,
        *,
        mode: RerankMode = "auto",
        model_name: str = "BAAI/bge-reranker-v2-m3",
        settings: Settings | None = None,
        gemini_client: Any | None = None,
        cross_encoder: Any | None = None,
    ) -> None:
        self.mode: RerankMode = mode
        self.model_name = model_name
        self._settings = settings or get_settings()
        self._gemini_client = gemini_client
        self._cross_encoder = cross_encoder

    def _lexical_cosine_score(self, query: str, hit: KnowledgeSearchHit) -> float:
        q_norm = normalize_unicode_nfc(query).strip()
        q_exact_list = _tokenize_list(q_norm, unaccented=False)
        q_unaccent_list = _tokenize_list(q_norm, unaccented=True)
        q_exact = set(q_exact_list)
        q_unaccent = set(q_unaccent_list)

        hay_text = f"{hit.title} {hit.section} {hit.content}"
        c_exact_list = _tokenize_list(hay_text, unaccented=False)
        c_unaccent_list = _tokenize_list(hay_text, unaccented=True)
        c_exact = set(c_exact_list)
        c_unaccent = set(c_unaccent_list)

        exact_cov = len(q_exact & c_exact) / max(len(q_exact), 1)
        unaccent_cov = len(q_unaccent & c_unaccent) / max(len(q_unaccent), 1)

        # Bigram overlap catches compound Vietnamese words (e.g. "bàn phím", "đổi trả")
        q_bi_exact = _bigrams(q_exact_list)
        c_bi_exact = _bigrams(c_exact_list)
        q_bi_unaccent = _bigrams(q_unaccent_list)
        c_bi_unaccent = _bigrams(c_unaccent_list)
        bi_cov = max(
            len(q_bi_exact & c_bi_exact) / max(len(q_bi_exact), 1),
            0.85 * len(q_bi_unaccent & c_bi_unaccent) / max(len(q_bi_unaccent), 1),
        ) if q_bi_unaccent else 0.0

        # Bonus for matching exact SKUs, VND numbers, or title terms
        q_entities = {m.lower() for m in _SKU_OR_NUM_RE.findall(q_norm)}
        c_entities = {m.lower() for m in _SKU_OR_NUM_RE.findall(hay_text)}
        entity_bonus = (
            0.25 * (len(q_entities & c_entities) / len(q_entities))
            if q_entities
            else 0.0
        )

        # Normalize RRF (typical max ~ 2/61 ~= 0.0328) into [0, 1] heuristic range
        rrf_norm = min(1.0, hit.rrf_score * 30.0)
        dense_clamped = max(0.0, min(1.0, hit.dense_score))

        has_diacritics = q_norm.lower() != strip_vi_accents(q_norm).lower()
        lexical_part = (
            0.35 * exact_cov + 0.15 * unaccent_cov + 0.25 * bi_cov
            if has_diacritics
            else 0.45 * unaccent_cov + 0.30 * bi_cov
        )
        score = (
            lexical_part
            + 0.15 * rrf_norm
            + 0.10 * dense_clamped
            + entity_bonus
        )
        return round(score, 6)

    def _rerank_lexical_cosine(
        self, query: str, hits: list[KnowledgeSearchHit], top_n: int
    ) -> list[RerankedHit]:
        scored = [
            RerankedHit(
                hit=h,
                rerank_score=self._lexical_cosine_score(query, h),
                rerank_mode_used="lexical_cosine",
            )
            for h in hits
        ]
        scored.sort(
            key=lambda item: (item.rerank_score, item.hit.rrf_score, item.hit.chunk_id),
            reverse=True,
        )
        return scored[: max(top_n, 1)]

    def _try_load_cross_encoder(self) -> Any | None:
        if self._cross_encoder is not None:
            return self._cross_encoder
        try:
            from sentence_transformers import CrossEncoder  # type: ignore

            self._cross_encoder = CrossEncoder(self.model_name)
            return self._cross_encoder
        except Exception:
            return None

    async def _rerank_cross_encoder(
        self, query: str, hits: list[KnowledgeSearchHit], top_n: int
    ) -> list[RerankedHit]:
        model = self._try_load_cross_encoder()
        if model is None:
            return self._rerank_lexical_cosine(query, hits, top_n)
        pairs = [(query, f"{h.title}\n{h.content}") for h in hits]
        raw_scores = await asyncio.to_thread(model.predict, pairs)
        scored = [
            RerankedHit(
                hit=h,
                rerank_score=float(score),
                rerank_mode_used="cross_encoder",
            )
            for h, score in zip(hits, raw_scores)
        ]
        scored.sort(key=lambda item: (item.rerank_score, item.hit.chunk_id), reverse=True)
        return scored[: max(top_n, 1)]

    async def _rerank_gemini(
        self, query: str, hits: list[KnowledgeSearchHit], top_n: int
    ) -> list[RerankedHit]:
        api_key = self._settings.GEMINI_API_KEY.strip()
        if not api_key and self._gemini_client is None:
            return self._rerank_lexical_cosine(query, hits, top_n)
        try:
            from google import genai
            from google.genai import types

            client = self._gemini_client or genai.Client(api_key=api_key)
            candidates = "\n".join(
                f"[{h.chunk_id}] {h.title}: {h.content[:500]}" for h in hits
            )
            prompt = (
                f"Query: {query}\n"
                "Score each candidate chunk for relevance to the query (0.0 to 1.0).\n"
                f"Candidates:\n{candidates}"
            )
            resp = await asyncio.wait_for(
                client.aio.models.generate_content(
                    model=self._settings.GEMINI_DECISION_MODEL,
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        temperature=0.0,
                        response_mime_type="application/json",
                        response_schema=_GeminiRerankPayload,
                    ),
                ),
                timeout=min(self._settings.GEMINI_TIMEOUT_SECONDS, 10.0),
            )
            parsed = getattr(resp, "parsed", None)
            if parsed is not None:
                payload = (
                    parsed
                    if isinstance(parsed, _GeminiRerankPayload)
                    else _GeminiRerankPayload.model_validate(parsed)
                )
            else:
                payload = _GeminiRerankPayload.model_validate(
                    json.loads(getattr(resp, "text", "") or "{}")
                )
            score_map = {item.chunk_id: float(item.relevance_score) for item in payload.scores}
            scored = [
                RerankedHit(
                    hit=h,
                    rerank_score=score_map.get(
                        h.chunk_id, self._lexical_cosine_score(query, h) * 0.5
                    ),
                    rerank_mode_used="gemini",
                )
                for h in hits
            ]
            scored.sort(
                key=lambda item: (item.rerank_score, item.hit.rrf_score, item.hit.chunk_id),
                reverse=True,
            )
            return scored[: max(top_n, 1)]
        except Exception as exc:
            log_event(
                _LOGGER,
                30,
                "reranker_gemini_fallback",
                error_type=type(exc).__name__,
            )
            return self._rerank_lexical_cosine(query, hits, top_n)

    async def rerank(
        self,
        query: str,
        hits: list[KnowledgeSearchHit],
        *,
        top_n: int = 8,
    ) -> list[RerankedHit]:
        """Rerank retrieval hits using configured mode; falls back cleanly to lexical_cosine."""
        if not hits:
            return []

        selected = self.mode
        if selected == "auto":
            if (
                self._settings.AI_PROVIDER_MODE == "real"
                and self._settings.GEMINI_API_KEY.strip()
            ):
                selected = "gemini"
            elif self._cross_encoder is not None:
                selected = "cross_encoder"
            else:
                selected = "lexical_cosine"

        if selected == "gemini":
            return await self._rerank_gemini(query, hits, top_n)
        if selected == "cross_encoder":
            return await self._rerank_cross_encoder(query, hits, top_n)
        return self._rerank_lexical_cosine(query, hits, top_n)
