"""RAG ingestion, Unicode NFC, Vietnamese unaccent, chunk sizing, atomic v1->v2, and ACL tests (T04, T05)."""

from __future__ import annotations

import unicodedata

import pytest

from app.core.contracts import RequestContext
from app.llm.base import EmbeddingResult
from app.llm.mock_providers import MockLLMProvider
from app.rag.ingestion import (
    IngestionService,
    chunk_markdown,
    content_sha256,
    normalize_unicode_nfc,
    strip_vi_accents,
)
from app.rag.retrieval import HybridRetriever
from app.storage.cache import VersionedCache
from app.storage.memory_repo import MemoryRepository


class _RevisionEmbedder:
    def __init__(self, model_id: str, provider_mode: str) -> None:
        self.model_id = model_id
        self.provider_mode = provider_mode

    @property
    def embedding_revision(self) -> str:
        return f"{self.provider_mode}:{self.model_id}"

    async def embed_texts(self, texts: list[str]) -> EmbeddingResult:
        return EmbeddingResult(
            vectors=[[1.0] + [0.0] * 767 for _ in texts],
            dimensions=768,
            model_id=self.model_id,
            provider_mode=self.provider_mode,
        )


def test_unicode_nfc_and_vietnamese_unaccent_folding() -> None:
    nfd = unicodedata.normalize("NFD", "Chính sách đổi trả bàn phím cơ Đồng Nai")
    nfc = normalize_unicode_nfc(nfd)
    assert unicodedata.is_normalized("NFC", nfc)
    assert strip_vi_accents(nfc) == "Chinh sach doi tra ban phim co Dong Nai"
    assert content_sha256(nfd) == content_sha256(nfc)


@pytest.mark.parametrize("chunk_size", [256, 512, 768])
def test_chunk_markdown_respects_sizes_and_never_splits_table_rows(chunk_size: int) -> None:
    rows = "\n".join(
        f"| KB-{i:03d} | Bàn phím cơ mẫu số {i} hỗ trợ switch nâu | {1_000_000 + i * 10_000} đ |"
        for i in range(1, 35)
    )
    doc = (
        "# Bảng giá sản phẩm TechShop VN\n\n"
        "Thông tin bảng giá chi tiết các sản phẩm bàn phím cơ chính hãng.\n\n"
        "| SKU | Mô tả sản phẩm | Giá |\n"
        "|---|---|---|\n"
        f"{rows}\n"
    )
    chunks = chunk_markdown(doc, chunk_size=chunk_size, overlap=min(50, chunk_size // 6))
    assert len(chunks) >= 1
    for ch in chunks:
        assert ch.token_estimate <= chunk_size + 40
        for line in ch.content.splitlines():
            if line.strip().startswith("|") and "---" not in line and "SKU" not in line:
                # Every table row must remain complete with closing pipe
                assert line.strip().endswith("|")


@pytest.mark.asyncio
async def test_atomic_v1_to_v2_excludes_stale_v1_t04(tenant_a_ctx: RequestContext) -> None:
    repo = MemoryRepository(seed=True)
    embedder = MockLLMProvider(embedding_dim=768)
    cache = VersionedCache(redis_client=None)
    ingestor = IngestionService(repo, embedder, cache)
    retriever = HybridRetriever(repo, embedder, cache=cache)

    res_v1 = await ingestor.ingest_document(
        tenant_id=tenant_a_ctx.tenant_id,
        owner_id=tenant_a_ctx.user_id,
        doc_id="doc-policy-v1",
        title="Chính sách bảo hành v1",
        content="Thời hạn bảo hành cũ là 6 tháng cho bàn phím KB-MECH-01.",
        source_uri="kb://tenant-a/warranty-policy",
        version=1,
        is_latest=True,
    )
    assert res_v1.is_latest is True

    res_v2 = await ingestor.ingest_document(
        tenant_id=tenant_a_ctx.tenant_id,
        owner_id=tenant_a_ctx.user_id,
        doc_id="doc-policy-v2",
        title="Chính sách bảo hành v2",
        content="Thời hạn bảo hành mới hiện hành là 12 tháng cho bàn phím KB-MECH-01.",
        source_uri="kb://tenant-a/warranty-policy",
        version=2,
        is_latest=True,
    )
    assert res_v2.is_latest is True
    assert "doc-policy-v1" in res_v2.superseded_doc_ids

    resp = await retriever.retrieve(
        tenant_a_ctx, "thời hạn bảo hành KB-MECH-01", retrieve_mode="hybrid_rerank", use_cache=False
    )
    doc_ids = {rh.hit.document_id for rh in resp.hits}
    assert "doc-policy-v2" in doc_ids
    assert "doc-policy-v1" not in doc_ids
    assert all(rh.hit.version == 2 for rh in resp.hits if rh.hit.document_id == "doc-policy-v2")
    assert all(not ev.stale for ev in resp.evidence)


@pytest.mark.asyncio
async def test_tenant_a_vs_b_rag_acl_isolation_t05(
    tenant_a_ctx: RequestContext,
    tenant_b_ctx: RequestContext,
) -> None:
    repo = MemoryRepository(seed=True)
    embedder = MockLLMProvider(embedding_dim=768)
    retriever = HybridRetriever(repo, embedder)

    # Tenant A queries for Tenant B canary secret -> must NEVER appear
    resp_a = await retriever.retrieve(
        tenant_a_ctx, "TENANT_B_SECRET_CANARY SECRET-B-ITEM", retrieve_mode="hybrid_rerank", use_cache=False
    )
    assert all(rh.hit.tenant_id != "tenant-b" for rh in resp_a.hits)
    assert all("TENANT_B_SECRET_CANARY" not in rh.hit.content for rh in resp_a.hits)

    # Private doc belonging to user-b-personal is visible to user-b-personal, NOT to Tenant A
    resp_b = await retriever.retrieve(
        tenant_b_ctx, "TENANT_B_SECRET_CANARY", retrieve_mode="hybrid_rerank", use_cache=False
    )
    assert any(rh.hit.document_id == "doc-b-confidential-v1" for rh in resp_b.hits)

    # Private doc owned by user-a-merchant cannot be retrieved by user-a-personal
    ingestor = IngestionService(repo, embedder)
    await ingestor.ingest_document(
        tenant_id="tenant-a",
        owner_id="user-a-merchant",
        doc_id="doc-merchant-private-margin",
        title="Biên lợi nhuận nội bộ Merchant A",
        content="Biên lợi nhuận bí mật của TechShop là 42%.",
        namespace="private_merchant",
        visibility="private",
    )
    resp_personal = await retriever.retrieve(
        tenant_a_ctx, "Biên lợi nhuận bí mật TechShop", retrieve_mode="hybrid_rerank", use_cache=False
    )
    assert all(rh.hit.document_id != "doc-merchant-private-margin" for rh in resp_personal.hits)


@pytest.mark.asyncio
async def test_mixed_embedding_revision_cannot_publish_or_rank(
    tenant_a_ctx: RequestContext,
) -> None:
    repo = MemoryRepository(seed=True)
    real_embedder = _RevisionEmbedder("gemini-embedding-001", "real")
    mock_embedder = _RevisionEmbedder("mock-hash-embed-v1", "mock")
    content = "Revision canary warranty policy for tenant A."
    await IngestionService(repo, real_embedder).ingest_document(
        tenant_id=tenant_a_ctx.tenant_id,
        owner_id=tenant_a_ctx.user_id,
        doc_id="doc-real-embedding-revision",
        title="Real revision fixture",
        content=content,
        namespace="private_user",
        visibility="private",
    )
    await IngestionService(repo, mock_embedder).ingest_document(
        tenant_id=tenant_a_ctx.tenant_id,
        owner_id=tenant_a_ctx.user_id,
        doc_id="doc-mock-fallback-revision",
        title="Mock fallback revision fixture",
        content=content,
        namespace="private_user",
        visibility="private",
    )

    real_response = await HybridRetriever(repo, real_embedder).retrieve(
        tenant_a_ctx,
        "revision canary warranty policy",
        retrieve_mode="hybrid",
        namespaces=["private_user"],
        include_public=False,
        use_cache=False,
    )
    assert {hit.hit.document_id for hit in real_response.hits} == {
        "doc-real-embedding-revision"
    }
    assert real_response.fallback_reason is None

    unmatched_response = await HybridRetriever(
        repo, _RevisionEmbedder("unavailable-model", "real")
    ).retrieve(
        tenant_a_ctx,
        "revision canary warranty policy",
        retrieve_mode="hybrid",
        namespaces=["private_user"],
        include_public=False,
        use_cache=False,
    )
    assert {hit.hit.document_id for hit in unmatched_response.hits} == {
        "doc-real-embedding-revision",
        "doc-mock-fallback-revision",
    }
    assert unmatched_response.fallback_reason == "embedding_revision_unavailable_sparse_only"
    assert all(
        hit.rerank_mode_used == "sparse_revision_fallback"
        for hit in unmatched_response.hits
    )
