"""CLI script to ingest curated Vietnamese markdown corpus (data/corpus/*.md) into RepositoryPort.

Usage:
    uv run --project services/ai python scripts/ingest/ingest_corpus.py --backend memory --verify-isolation
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any

_REPO_ROOT = Path(__file__).resolve().parents[2]
_AI_ROOT = _REPO_ROOT / "services" / "ai"
if str(_AI_ROOT) not in sys.path:
    sys.path.insert(0, str(_AI_ROOT))

from app.core.auth import resolve_request_context  # noqa: E402
from app.core.config import get_settings  # noqa: E402
from app.llm.factory import create_llm_bundle  # noqa: E402
from app.rag.ingestion import IngestionService  # noqa: E402
from app.rag.retrieval import HybridRetriever  # noqa: E402
from app.storage.cache import VersionedCache  # noqa: E402
from app.storage.memory_repo import MemoryRepository  # noqa: E402
from app.storage.postgres_repo import PostgresRepository  # noqa: E402


async def ingest_all(
    *,
    corpus_dir: Path,
    backend: str,
    chunk_size: int,
    overlap: int,
    verify_isolation: bool,
) -> dict[str, Any]:
    settings = get_settings()
    llm_bundle = create_llm_bundle(settings)
    cache = VersionedCache(settings.REDIS_URL if settings.APP_ENV != "test" else None)

    selected_backend = backend
    if selected_backend == "auto":
        selected_backend = (
            "postgres"
            if settings.STORAGE_BACKEND == "postgres" and settings.DATABASE_URL.strip()
            else "memory"
        )

    repo: MemoryRepository | PostgresRepository
    if selected_backend == "postgres":
        if not settings.DATABASE_URL.strip():
            raise RuntimeError(
                "DATABASE_URL is required when --backend postgres is specified"
            )
        repo = PostgresRepository(settings.DATABASE_URL)
        await repo.open()
    else:
        repo = MemoryRepository(seed=True)

    try:
        ingestion = IngestionService(repo, llm_bundle.embedder, cache)
        md_files = sorted(corpus_dir.glob("*.md"))
        results: list[dict[str, Any]] = []
        total_chunks = 0
        for path in md_files:
            res = await ingestion.ingest_markdown_file(
                path, chunk_size=chunk_size, overlap=overlap
            )
            total_chunks += res.chunk_count
            results.append(
                {
                    "file": path.name,
                    "document_id": res.document_id,
                    "tenant_id": res.tenant_id,
                    "version": res.version,
                    "is_latest": res.is_latest,
                    "chunk_count": res.chunk_count,
                    "skipped": res.skipped,
                    "superseded_doc_ids": res.superseded_doc_ids,
                }
            )

        summary: dict[str, Any] = {
            "backend": selected_backend,
            "corpus_dir": str(corpus_dir),
            "chunk_size": chunk_size,
            "overlap": overlap,
            "files_processed": len(results),
            "total_chunks_ingested": total_chunks,
            "documents": results,
        }

        if verify_isolation:
            retriever = HybridRetriever(repo, llm_bundle.embedder, cache=cache)
            ctx_a = resolve_request_context(
                x_demo_token="demo-token-personal-a", settings=settings
            )
            ctx_b = resolve_request_context(
                x_demo_token="demo-token-personal-b", settings=settings
            )
            hit_a_secret = await retriever.retrieve(
                ctx_a,
                "TENANT_B_SECRET_POLICY_991",
                retrieve_mode="hybrid_rerank",
                use_cache=False,
            )
            hit_b_secret = await retriever.retrieve(
                ctx_b,
                "TENANT_B_SECRET_POLICY_991",
                retrieve_mode="hybrid_rerank",
                use_cache=False,
            )
            hit_a_return = await retriever.retrieve(
                ctx_a,
                "chinh sach doi tra 14 ngay TechShop",
                retrieve_mode="hybrid_rerank",
                use_cache=False,
            )
            tenant_a_leaked = any(
                "TENANT_B_SECRET_POLICY_991" in (ev.snippet or "")
                for ev in hit_a_secret.evidence
            )
            tenant_b_found = any(
                "TENANT_B_SECRET_POLICY_991" in (ev.snippet or "")
                for ev in hit_b_secret.evidence
            )
            stale_v1_returned = any(
                "merchant-a-return-policy-v1" in ev.id
                for ev in hit_a_return.evidence
            )
            v2_returned = any(
                "merchant-a-return-policy-v2" in ev.id
                for ev in hit_a_return.evidence
            )
            summary["verification"] = {
                "tenant_a_isolated_from_tenant_b_secret": not tenant_a_leaked,
                "tenant_b_can_read_own_secret": tenant_b_found,
                "stale_v1_excluded": not stale_v1_returned,
                "latest_v2_retrieved": v2_returned,
            }
            if (
                tenant_a_leaked
                or not tenant_b_found
                or stale_v1_returned
                or not v2_returned
            ):
                raise RuntimeError(
                    f"Corpus isolation/versioning verification failed: {summary['verification']}"
                )

        return summary
    finally:
        await cache.close()
        if isinstance(repo, PostgresRepository):
            await repo.close()


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Ingest TrustPay AI Vietnamese markdown corpus into RepositoryPort"
    )
    parser.add_argument(
        "--corpus-dir",
        type=Path,
        default=_REPO_ROOT / "data" / "corpus",
        help="Path to directory containing *.md corpus files",
    )
    parser.add_argument(
        "--backend",
        choices=["memory", "postgres", "auto"],
        default="memory",
        help="Storage backend to ingest into",
    )
    parser.add_argument(
        "--chunk-size",
        type=int,
        default=450,
        help="Target chunk token size (e.g. 256, 450, 512, 768)",
    )
    parser.add_argument(
        "--overlap",
        type=int,
        default=75,
        help="Chunk overlap token budget",
    )
    parser.add_argument(
        "--verify-isolation",
        action="store_true",
        help="Run post-ingest cross-tenant ACL and v1/v2 version verification",
    )
    args = parser.parse_args()

    result = asyncio.run(
        ingest_all(
            corpus_dir=args.corpus_dir,
            backend=args.backend,
            chunk_size=args.chunk_size,
            overlap=args.overlap,
            verify_isolation=args.verify_isolation,
        )
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
