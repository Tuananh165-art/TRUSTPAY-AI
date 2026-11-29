"""Knowledge document management routes with ACL, versioning, and cache invalidation."""

from __future__ import annotations

import uuid
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel, Field

from app.api.deps import get_ingestion_service, get_repo
from app.core.auth import get_request_context
from app.core.contracts import RequestContext
from app.rag.ingestion import IngestionService
from app.storage.base import KnowledgeDocumentRecord, RepositoryPort

router = APIRouter(prefix="/api/v1/knowledge", tags=["knowledge"])


class IngestDocumentRequest(BaseModel):
    doc_id: str | None = None
    title: str = Field(min_length=1, max_length=300)
    content: str = Field(min_length=1)
    source_uri: str | None = None
    namespace: Literal[
        "public_faq",
        "merchant_catalog",
        "personal_finance_edu",
        "private_user",
        "private_merchant",
    ] = "merchant_catalog"
    visibility: Literal["public", "tenant", "private"] = "tenant"
    version: int = Field(default=1, ge=1)
    is_latest: bool = True


def _serialize_doc(doc: KnowledgeDocumentRecord) -> dict[str, Any]:
    return {
        "id": doc.id,
        "tenant_id": doc.tenant_id,
        "owner_id": doc.owner_id,
        "namespace": doc.namespace,
        "title": doc.title,
        "source_uri": doc.source_uri,
        "visibility": doc.visibility,
        "version": doc.version,
        "is_latest": doc.is_latest,
        "created_at": doc.created_at.isoformat(),
    }


@router.get("/documents")
async def list_knowledge_documents(
    namespace: str | None = Query(default=None),
    ctx: RequestContext = Depends(get_request_context),
    repo: RepositoryPort = Depends(get_repo),
) -> dict[str, Any]:
    docs = await repo.list_knowledge_documents(
        ctx.tenant_id, ctx.user_id, namespace=namespace
    )
    return {"items": [_serialize_doc(d) for d in docs]}


@router.post("/documents", status_code=status.HTTP_201_CREATED)
async def ingest_knowledge_document(
    body: IngestDocumentRequest,
    ctx: RequestContext = Depends(get_request_context),
    ingestion: IngestionService = Depends(get_ingestion_service),
    repo: RepositoryPort = Depends(get_repo),
) -> dict[str, Any]:
    doc_id = (body.doc_id or "").strip() or f"doc-{uuid.uuid4().hex[:12]}"
    result = await ingestion.ingest_document(
        tenant_id=ctx.tenant_id,
        owner_id=ctx.user_id,
        doc_id=doc_id,
        title=body.title,
        content=body.content,
        namespace=body.namespace,
        visibility=body.visibility,
        source_uri=body.source_uri,
        locale=ctx.locale,
        version=body.version,
        is_latest=body.is_latest,
    )
    stored = await repo.get_knowledge_document(
        ctx.tenant_id, ctx.user_id, result.document_id
    )
    return _serialize_doc(stored)


@router.delete("/documents/{doc_id}")
async def delete_knowledge_document(
    doc_id: str,
    ctx: RequestContext = Depends(get_request_context),
    ingestion: IngestionService = Depends(get_ingestion_service),
) -> dict[str, Any]:
    deleted = await ingestion.delete_document(ctx.tenant_id, ctx.user_id, doc_id)
    return {
        "deleted": bool(deleted),
        "resource_id": doc_id,
        "cache_invalidated": bool(deleted),
    }
