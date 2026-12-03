"""ACL-enforced hybrid retriever (dense + dual Vietnamese FTS + RRF + rerank + EvidenceRef packing)."""

from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, Field

from app.core.contracts import EvidenceRef, RequestContext
from app.llm.base import EmbeddingAdapter
from app.rag.ingestion import normalize_unicode_nfc
from app.rag.reranker import RerankedHit, Reranker
from app.storage.base import KnowledgeSearchHit, RepositoryPort
from app.storage.cache import VersionedCache

RetrieveMode = Literal["dense", "hybrid", "hybrid_rerank"]


class RetrievalResponse(BaseModel):
    query: str
    retrieve_mode: RetrieveMode
    hits: list[RerankedHit] = Field(default_factory=list)
    evidence: list[EvidenceRef] = Field(default_factory=list)
    cache_hit: bool = False
    latency_ms: float = 0.0
    candidate_count: int = 0
    fallback_reason: str | None = None


def _is_hit_authorized(
    hit: KnowledgeSearchHit, ctx: RequestContext, *, include_public: bool
) -> bool:
    if hit.visibility == "public":
        return include_public
    if hit.tenant_id != ctx.tenant_id:
        return False
    if hit.visibility == "tenant":
        return True
    if hit.visibility == "private":
        return hit.owner_id == ctx.user_id
    return False


def _pack_evidence_refs(
    reranked_hits: list[RerankedHit],
    *,
    retrieved_at: str,
    max_snippet_chars: int = 900,
) -> list[EvidenceRef]:
    refs: list[EvidenceRef] = []
    for item in reranked_hits:
        h = item.hit
        section_label = h.section.strip() or "main"
        refs.append(
            EvidenceRef(
                id=h.chunk_id,
                source_type="knowledge_chunk",
                source_uri=h.source_uri,
                document_version=f"v{h.version}",
                span=f"section={section_label};chars={h.char_start}-{h.char_end}",
                retrieved_at=retrieved_at,
                trust_class=h.trust_class,  # type: ignore[arg-type]
                title=h.title,
                snippet=h.content[:max_snippet_chars],
                # Never claim uncalibrated rerank/RRF score is calibrated confidence
                confidence=None,
                stale=False,
            )
        )
    return refs


class HybridRetriever:
    """Tenant/owner/version-isolated retriever supporting dense, hybrid, and hybrid_rerank modes."""

    def __init__(
        self,
        repo: RepositoryPort,
        embedder: EmbeddingAdapter,
        reranker: Reranker | None = None,
        cache: VersionedCache | None = None,
    ) -> None:
        self._repo = repo
        self._embedder = embedder
        self._reranker = reranker or Reranker(mode="lexical_cosine")
        self._cache = cache

    async def retrieve(
        self,
        ctx: RequestContext,
        query: str,
        *,
        retrieve_mode: RetrieveMode = "hybrid_rerank",
        namespaces: list[str] | None = None,
        include_public: bool = True,
        dense_top_k: int = 20,
        sparse_top_k: int = 20,
        rrf_top_k: int = 8,
        pack_top_k: int = 5,
        use_cache: bool = True,
    ) -> RetrievalResponse:
        started = time.perf_counter()
        normalized_q = normalize_unicode_nfc(query).strip()
        if not normalized_q:
            return RetrievalResponse(
                query="",
                retrieve_mode=retrieve_mode,
                hits=[],
                evidence=[],
                cache_hit=False,
                latency_ms=0.0,
                candidate_count=0,
            )

        pack_k = max(1, min(int(pack_top_k), 6))
        cache_ns = "faq" if namespaces == ["public_faq"] else "retrieval"
        cache_scope = f"user:{ctx.user_id}:{retrieve_mode}"
        configured_revision = self._embedder.embedding_revision
        cache_payload = {
            "q": normalized_q,
            "ns": sorted(namespaces) if namespaces else None,
            "pub": include_public,
            "pack_k": pack_k,
            "rrf_k": rrf_top_k,
            "embedding_revision": configured_revision,
        }

        if use_cache and self._cache is not None and configured_revision is not None:
            cached = await self._cache.get(
                ns=cache_ns,
                tenant_id=ctx.tenant_id,
                scope=cache_scope,
                locale=ctx.locale,
                payload_or_hash=cache_payload,
            )
            if isinstance(cached, dict) and "hits" in cached:
                cached_hits = [
                    RerankedHit.model_validate(item) for item in cached["hits"]
                ]
                # Defense-in-depth ACL check even on cached hits
                authorized_hits = [
                    rh
                    for rh in cached_hits
                    if _is_hit_authorized(rh.hit, ctx, include_public=include_public)
                ]
                now_iso = datetime.now(timezone.utc).isoformat()
                elapsed_ms = round((time.perf_counter() - started) * 1000.0, 2)
                return RetrievalResponse(
                    query=normalized_q,
                    retrieve_mode=retrieve_mode,
                    hits=authorized_hits,
                    evidence=_pack_evidence_refs(authorized_hits, retrieved_at=now_iso),
                    cache_hit=True,
                    latency_ms=elapsed_ms,
                    candidate_count=int(cached.get("candidate_count", len(authorized_hits))),
                    fallback_reason=cached.get("fallback_reason"),
                )

        embed_res = await self._embedder.embed_texts([normalized_q])
        query_embedding = embed_res.vectors[0] if embed_res.vectors else None
        embedding_revision = f"{embed_res.provider_mode}:{embed_res.model_id}"
        fallback_reason: str | None = None

        if retrieve_mode == "dense":
            raw_hits = await self._repo.search_knowledge_hybrid(
                ctx.tenant_id,
                ctx.user_id,
                query_text="",
                query_embedding=query_embedding,
                embedding_revision=embedding_revision,
                namespaces=namespaces,
                include_public=include_public,
                dense_top_k=dense_top_k,
                sparse_top_k=0,
                limit=pack_k,
            )
        else:
            raw_hits = await self._repo.search_knowledge_hybrid(
                ctx.tenant_id,
                ctx.user_id,
                query_text=normalized_q,
                query_embedding=query_embedding,
                embedding_revision=embedding_revision,
                namespaces=namespaces,
                include_public=include_public,
                dense_top_k=dense_top_k,
                sparse_top_k=sparse_top_k,
                limit=max(rrf_top_k, pack_k),
            )

        if not raw_hits and query_embedding is not None and retrieve_mode != "dense":
            raw_hits = await self._repo.search_knowledge_hybrid(
                ctx.tenant_id,
                ctx.user_id,
                query_text=normalized_q,
                query_embedding=None,
                sparse_only=True,
                namespaces=namespaces,
                include_public=include_public,
                dense_top_k=dense_top_k,
                sparse_top_k=sparse_top_k,
                limit=max(rrf_top_k, pack_k),
            )
            fallback_reason = "embedding_revision_unavailable_sparse_only"

        # Defense-in-depth ACL verification after repository query
        acl_hits = [
            h
            for h in raw_hits
            if _is_hit_authorized(h, ctx, include_public=include_public)
        ]

        if retrieve_mode == "dense":
            reranked = [
                RerankedHit(
                    hit=h,
                    rerank_score=round(float(h.dense_score), 6),
                    rerank_mode_used="dense_only",
                )
                for h in acl_hits[:pack_k]
            ]
        elif fallback_reason is not None:
            reranked = [
                RerankedHit(
                    hit=h,
                    rerank_score=round(float(h.sparse_score), 6),
                    rerank_mode_used="sparse_revision_fallback",
                )
                for h in acl_hits[:pack_k]
            ]
        elif retrieve_mode == "hybrid":
            reranked = [
                RerankedHit(
                    hit=h,
                    rerank_score=round(float(h.rrf_score), 6),
                    rerank_mode_used="hybrid_rrf",
                )
                for h in acl_hits[:pack_k]
            ]
        else:
            reranked = await self._reranker.rerank(
                normalized_q, acl_hits[: max(rrf_top_k, pack_k)], top_n=pack_k
            )

        now_iso = datetime.now(timezone.utc).isoformat()
        evidence = _pack_evidence_refs(reranked, retrieved_at=now_iso)
        elapsed_ms = round((time.perf_counter() - started) * 1000.0, 2)

        if (
            use_cache
            and self._cache is not None
            and configured_revision == embedding_revision
        ):
            await self._cache.set(
                ns=cache_ns,
                tenant_id=ctx.tenant_id,
                scope=cache_scope,
                locale=ctx.locale,
                payload_or_hash=cache_payload,
                value={
                    "candidate_count": len(acl_hits),
                    "hits": [rh.model_dump(mode="json") for rh in reranked],
                    "fallback_reason": fallback_reason,
                },
            )

        return RetrievalResponse(
            query=normalized_q,
            retrieve_mode=retrieve_mode,
            hits=reranked,
            evidence=evidence,
            cache_hit=False,
            latency_ms=elapsed_ms,
            candidate_count=len(acl_hits),
            fallback_reason=fallback_reason,
        )
