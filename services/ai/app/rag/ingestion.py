"""Vietnamese-aware corpus ingestion, NFC normalization, structure-aware chunking, and atomic versioning."""

from __future__ import annotations

import hashlib
import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, Field

from app.core.errors import ValidationAppError
from app.llm.base import EmbeddingAdapter
from app.storage.base import (
    KnowledgeChunkRecord,
    KnowledgeDocumentRecord,
    RepositoryPort,
    ResourceNotFoundError,
    utc_now,
)
from app.storage.cache import VersionedCache

_ALLOWED_NAMESPACES = {
    "public_faq",
    "merchant_catalog",
    "personal_finance_edu",
    "private_user",
    "private_merchant",
}
_ALLOWED_VISIBILITY = {"public", "tenant", "private"}
_ALLOWED_TRUST_CLASSES = {
    "TRUSTED_INTERNAL",
    "UNTRUSTED_WEB",
    "UNTRUSTED_A2A_PEER",
    "UNTRUSTED_USER_MEDIA",
}

_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$")
_TABLE_SEP_RE = re.compile(r"^\s*\|?(?:\s*:?-+:?\s*\|)+\s*:?-*:?\s*\|?\s*$")
_TOKEN_RE = re.compile(r"\w+|[^\w\s]", re.UNICODE)


def normalize_unicode_nfc(text: str) -> str:
    """Normalize text to Unicode NFC while preserving Vietnamese diacritics."""
    return unicodedata.normalize("NFC", text or "")


def strip_vi_accents(text: str) -> str:
    """Strip Vietnamese diacritics and fold đ/Đ -> d/D for accent-insensitive matching."""
    nfd = unicodedata.normalize("NFD", normalize_unicode_nfc(text))
    stripped = "".join(ch for ch in nfd if unicodedata.category(ch) != "Mn")
    return unicodedata.normalize(
        "NFC", stripped.replace("đ", "d").replace("Đ", "D")
    )


def content_sha256(text: str) -> str:
    """Compute SHA-256 hex digest over Unicode NFC normalized text."""
    normalized = normalize_unicode_nfc(text)
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def _estimate_tokens(text: str) -> int:
    if not text or not text.strip():
        return 0
    return max(1, len(_TOKEN_RE.findall(text)))


@dataclass(frozen=True)
class _StructuralBlock:
    kind: Literal["heading", "table", "code", "paragraph"]
    section: str
    text: str
    char_start: int
    char_end: int


class ChunkSpan(BaseModel):
    """Single markdown-aware chunk with exact character offsets and content hash."""

    chunk_index: int = Field(ge=0)
    section: str = ""
    char_start: int = Field(ge=0)
    char_end: int = Field(ge=0)
    content: str
    content_hash: str
    token_estimate: int = Field(ge=1)


def _split_markdown_blocks(text: str) -> list[_StructuralBlock]:
    """Split normalized markdown into structural blocks without breaking table rows or code fences."""
    blocks: list[_StructuralBlock] = []
    lines = text.splitlines(keepends=True)
    n = len(lines)
    offsets: list[int] = []
    pos = 0
    for ln in lines:
        offsets.append(pos)
        pos += len(ln)

    current_section = "main"
    i = 0
    while i < n:
        raw_line = lines[i]
        stripped = raw_line.strip()
        if not stripped:
            i += 1
            continue

        # 1. Markdown heading
        heading_m = _HEADING_RE.match(stripped)
        if heading_m:
            current_section = heading_m.group(2).strip()
            blocks.append(
                _StructuralBlock(
                    kind="heading",
                    section=current_section,
                    text=raw_line.rstrip("\r\n"),
                    char_start=offsets[i],
                    char_end=offsets[i] + len(raw_line.rstrip("\r\n")),
                )
            )
            i += 1
            continue

        # 2. Fenced code block
        if stripped.startswith("```"):
            start_i = i
            i += 1
            while i < n and not lines[i].strip().startswith("```"):
                i += 1
            if i < n:
                i += 1
            block_text = "".join(lines[start_i:i]).rstrip("\r\n")
            blocks.append(
                _StructuralBlock(
                    kind="code",
                    section=current_section,
                    text=block_text,
                    char_start=offsets[start_i],
                    char_end=offsets[start_i] + len(block_text),
                )
            )
            continue

        # 3. Markdown table (pipe rows)
        if "|" in stripped and (
            (i + 1 < n and _TABLE_SEP_RE.match(lines[i + 1].strip()))
            or stripped.startswith("|")
        ):
            start_i = i
            while i < n and lines[i].strip() and "|" in lines[i]:
                i += 1
            block_text = "".join(lines[start_i:i]).rstrip("\r\n")
            blocks.append(
                _StructuralBlock(
                    kind="table",
                    section=current_section,
                    text=block_text,
                    char_start=offsets[start_i],
                    char_end=offsets[start_i] + len(block_text),
                )
            )
            continue

        # 4. Paragraph / list block until blank line, heading, fence, or table
        start_i = i
        while i < n:
            cur = lines[i].strip()
            if not cur:
                break
            if i > start_i:
                if _HEADING_RE.match(cur) or cur.startswith("```"):
                    break
                if "|" in cur and (
                    cur.startswith("|")
                    or (i + 1 < n and _TABLE_SEP_RE.match(lines[i + 1].strip()))
                ):
                    break
            i += 1
        block_text = "".join(lines[start_i:i]).rstrip("\r\n")
        blocks.append(
            _StructuralBlock(
                kind="paragraph",
                section=current_section,
                text=block_text,
                char_start=offsets[start_i],
                char_end=offsets[start_i] + len(block_text),
            )
        )

    return blocks


def _split_oversized_table(
    block: _StructuralBlock, chunk_size: int
) -> list[_StructuralBlock]:
    """Split an oversized markdown table strictly on complete row boundaries, keeping header rows."""
    raw_lines = block.text.splitlines()
    if len(raw_lines) <= 2:
        return [block]

    has_header = len(raw_lines) >= 2 and bool(_TABLE_SEP_RE.match(raw_lines[1].strip()))
    header_lines = raw_lines[:2] if has_header else []
    body_lines = raw_lines[2:] if has_header else raw_lines
    header_prefix = "\n".join(header_lines)
    header_tokens = _estimate_tokens(header_prefix)

    segments: list[_StructuralBlock] = []
    cur_rows: list[str] = []
    cur_tokens = header_tokens
    running_offset = block.char_start + (
        len(header_prefix) + 1 if header_prefix else 0
    )
    seg_start = block.char_start

    for row in body_lines:
        row_tokens = _estimate_tokens(row)
        if cur_rows and cur_tokens + row_tokens > chunk_size:
            seg_text = (
                f"{header_prefix}\n" + "\n".join(cur_rows)
                if header_prefix
                else "\n".join(cur_rows)
            )
            segments.append(
                _StructuralBlock(
                    kind="table",
                    section=block.section,
                    text=seg_text,
                    char_start=seg_start,
                    char_end=min(block.char_end, seg_start + len(seg_text)),
                )
            )
            seg_start = running_offset
            cur_rows = [row]
            cur_tokens = header_tokens + row_tokens
        else:
            cur_rows.append(row)
            cur_tokens += row_tokens
        running_offset += len(row) + 1

    if cur_rows:
        seg_text = (
            f"{header_prefix}\n" + "\n".join(cur_rows)
            if header_prefix
            else "\n".join(cur_rows)
        )
        segments.append(
            _StructuralBlock(
                kind="table",
                section=block.section,
                text=seg_text,
                char_start=seg_start,
                char_end=min(block.char_end, max(seg_start + len(seg_text), block.char_end)),
            )
        )
    return segments or [block]


def _split_oversized_paragraph(
    block: _StructuralBlock, chunk_size: int, overlap: int
) -> list[_StructuralBlock]:
    """Split an oversized non-table paragraph along sentence or whitespace word boundaries."""
    words = block.text.split()
    if len(words) <= 1 or _estimate_tokens(block.text) <= chunk_size:
        return [block]

    parts: list[_StructuralBlock] = []
    step_words = max(1, int(chunk_size * 0.75))
    overlap_words = min(max(0, int(overlap * 0.75)), max(0, step_words - 1))

    idx = 0
    cursor = 0
    while idx < len(words):
        window = words[idx : idx + step_words]
        chunk_str = " ".join(window)
        while _estimate_tokens(chunk_str) > chunk_size and len(window) > 1:
            window = window[:-1]
            chunk_str = " ".join(window)
        pos = block.text.find(window[0], cursor) if window else cursor
        if pos < 0:
            pos = cursor
        c_start = block.char_start + pos
        c_end = min(block.char_end, c_start + len(chunk_str))
        parts.append(
            _StructuralBlock(
                kind=block.kind,
                section=block.section,
                text=chunk_str,
                char_start=c_start,
                char_end=c_end,
            )
        )
        if idx + len(window) >= len(words):
            break
        advance = max(1, len(window) - overlap_words)
        idx += advance
        cursor = max(0, pos)
    return parts


def chunk_markdown(
    text: str,
    *,
    chunk_size: int = 450,
    overlap: int = 75,
) -> list[ChunkSpan]:
    """Chunk markdown text by headings, tables, and paragraphs without splitting table rows mid-row.

    Supports ablation chunk sizes (e.g. 256, 450, 512, 768 tokens).
    """
    if chunk_size < 32:
        raise ValueError(f"chunk_size must be >= 32, got {chunk_size}")
    if overlap < 0 or overlap >= chunk_size:
        raise ValueError(f"overlap must satisfy 0 <= overlap < chunk_size, got {overlap}")

    normalized = normalize_unicode_nfc(text).strip()
    if not normalized:
        return []

    raw_blocks = _split_markdown_blocks(normalized)
    expanded_blocks: list[_StructuralBlock] = []
    for blk in raw_blocks:
        toks = _estimate_tokens(blk.text)
        if toks <= chunk_size:
            expanded_blocks.append(blk)
        elif blk.kind == "table":
            expanded_blocks.extend(_split_oversized_table(blk, chunk_size))
        else:
            expanded_blocks.extend(_split_oversized_paragraph(blk, chunk_size, overlap))

    chunks: list[ChunkSpan] = []
    current_blocks: list[_StructuralBlock] = []
    current_tokens = 0

    def _flush() -> None:
        if not current_blocks:
            return
        joined = "\n\n".join(b.text for b in current_blocks)
        section = next(
            (b.section for b in reversed(current_blocks) if b.section),
            "main",
        )
        c_start = current_blocks[0].char_start
        c_end = current_blocks[-1].char_end
        chunks.append(
            ChunkSpan(
                chunk_index=len(chunks),
                section=section,
                char_start=c_start,
                char_end=max(c_end, c_start + len(joined)),
                content=joined,
                content_hash=content_sha256(joined),
                token_estimate=_estimate_tokens(joined),
            )
        )

    for blk in expanded_blocks:
        blk_tokens = _estimate_tokens(blk.text)
        # Keep a heading attached to the next block when starting fresh
        if (
            current_blocks
            and current_tokens + blk_tokens > chunk_size
            and not (len(current_blocks) == 1 and current_blocks[0].kind == "heading")
        ):
            _flush()
            # Carry complete trailing blocks within overlap budget (never partial table rows)
            carry: list[_StructuralBlock] = []
            carry_tokens = 0
            if overlap > 0:
                for prev in reversed(current_blocks):
                    if prev.kind == "table":
                        continue
                    ptoks = _estimate_tokens(prev.text)
                    if carry_tokens + ptoks <= overlap and ptoks + blk_tokens <= chunk_size:
                        carry.insert(0, prev)
                        carry_tokens += ptoks
                    else:
                        break
            current_blocks = carry
            current_tokens = carry_tokens

        current_blocks.append(blk)
        current_tokens += blk_tokens

    _flush()
    return chunks


class ParsedMarkdownDocument(BaseModel):
    doc_id: str
    tenant_id: str
    owner_id: str
    namespace: Literal[
        "public_faq",
        "merchant_catalog",
        "personal_finance_edu",
        "private_user",
        "private_merchant",
    ]
    visibility: Literal["public", "tenant", "private"]
    source_uri: str
    source_type: str
    trust_class: Literal[
        "TRUSTED_INTERNAL",
        "UNTRUSTED_WEB",
        "UNTRUSTED_A2A_PEER",
        "UNTRUSTED_USER_MEDIA",
    ]
    title: str
    locale: str = "vi-VN"
    version: int = Field(default=1, ge=1)
    is_latest: bool = True
    corpus_source: Literal["synthetic", "factual"] = "synthetic"
    updated_at: datetime | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    body: str


def parse_markdown_frontmatter(
    raw_text: str, *, fallback_id: str = "doc-unknown"
) -> ParsedMarkdownDocument:
    """Parse YAML frontmatter + NFC-normalized markdown body from a corpus .md file."""
    text = normalize_unicode_nfc(raw_text).lstrip("\ufeff")
    meta: dict[str, Any] = {}
    body = text

    if text.startswith("---"):
        lines = text.splitlines(keepends=True)
        end_idx: int | None = None
        for idx in range(1, len(lines)):
            if lines[idx].strip() == "---":
                end_idx = idx
                break
        if end_idx is not None:
            fm_raw = "".join(lines[1:end_idx])
            loaded = yaml.safe_load(fm_raw) or {}
            if not isinstance(loaded, dict):
                raise ValidationAppError("YAML frontmatter must be a mapping")
            meta = dict(loaded)
            body = "".join(lines[end_idx + 1 :]).strip()

    doc_id = str(meta.get("doc_id") or fallback_id).strip()
    tenant_id = str(meta.get("tenant_id") or "tenant-a").strip()
    owner_id = str(meta.get("owner_id") or "user-a-personal").strip()
    visibility = str(meta.get("visibility") or "tenant").strip()
    namespace = str(meta.get("namespace") or "").strip()
    if not namespace:
        if visibility == "public":
            namespace = "public_faq"
        elif visibility == "private":
            namespace = "private_user"
        else:
            namespace = "merchant_catalog"

    if namespace not in _ALLOWED_NAMESPACES:
        raise ValidationAppError(f"Unsupported corpus namespace: {namespace!r}")
    if visibility not in _ALLOWED_VISIBILITY:
        raise ValidationAppError(f"Unsupported visibility: {visibility!r}")

    trust_class = str(meta.get("trust_class") or "TRUSTED_INTERNAL").strip()
    if trust_class not in _ALLOWED_TRUST_CLASSES:
        raise ValidationAppError(f"Unsupported trust_class: {trust_class!r}")

    extra_keys = {
        k: v
        for k, v in meta.items()
        if k
        not in {
            "doc_id",
            "tenant_id",
            "owner_id",
            "namespace",
            "visibility",
            "source_uri",
            "source_type",
            "trust_class",
            "title",
            "locale",
            "version",
            "is_latest",
            "corpus_source",
            "updated_at",
        }
    }

    updated_at_raw = meta.get("updated_at")
    parsed_updated: datetime | None = None
    if isinstance(updated_at_raw, datetime):
        parsed_updated = updated_at_raw
    elif isinstance(updated_at_raw, str) and updated_at_raw.strip():
        parsed_updated = datetime.fromisoformat(
            updated_at_raw.strip().replace("Z", "+00:00")
        )

    return ParsedMarkdownDocument(
        doc_id=doc_id,
        tenant_id=tenant_id,
        owner_id=owner_id,
        namespace=namespace,  # type: ignore[arg-type]
        visibility=visibility,  # type: ignore[arg-type]
        source_uri=str(meta.get("source_uri") or f"kb://{tenant_id}/{doc_id}"),
        source_type=str(meta.get("source_type") or "markdown"),
        trust_class=trust_class,  # type: ignore[arg-type]
        title=str(meta.get("title") or doc_id),
        locale=str(meta.get("locale") or "vi-VN"),
        version=int(meta.get("version", 1)),
        is_latest=bool(meta.get("is_latest", True)),
        corpus_source=str(meta.get("corpus_source") or "synthetic"),  # type: ignore[arg-type]
        updated_at=parsed_updated,
        metadata=extra_keys,
        body=body,
    )


class IngestResult(BaseModel):
    document_id: str
    tenant_id: str
    version: int
    is_latest: bool
    chunk_count: int
    content_hash: str
    skipped: bool = False
    superseded_doc_ids: list[str] = Field(default_factory=list)


class IngestionService:
    """Ingests markdown documents into RepositoryPort with deduplication, atomic versioning, and cache invalidation."""

    def __init__(
        self,
        repo: RepositoryPort,
        embedder: EmbeddingAdapter,
        cache: VersionedCache | None = None,
    ) -> None:
        self._repo = repo
        self._embedder = embedder
        self._cache = cache

    async def ingest_document(
        self,
        *,
        tenant_id: str,
        owner_id: str,
        doc_id: str,
        title: str,
        content: str,
        namespace: Literal[
            "public_faq",
            "merchant_catalog",
            "personal_finance_edu",
            "private_user",
            "private_merchant",
        ] = "merchant_catalog",
        visibility: Literal["public", "tenant", "private"] = "tenant",
        source_uri: str | None = None,
        source_type: str = "markdown",
        trust_class: Literal[
            "TRUSTED_INTERNAL",
            "UNTRUSTED_WEB",
            "UNTRUSTED_A2A_PEER",
            "UNTRUSTED_USER_MEDIA",
        ] = "TRUSTED_INTERNAL",
        locale: str = "vi-VN",
        version: int = 1,
        is_latest: bool = True,
        corpus_source: Literal["synthetic", "factual"] = "synthetic",
        metadata: dict[str, Any] | None = None,
        chunk_size: int = 450,
        overlap: int = 75,
        force: bool = False,
    ) -> IngestResult:
        if namespace not in _ALLOWED_NAMESPACES:
            raise ValidationAppError(f"Unsupported namespace: {namespace!r}")
        if visibility not in _ALLOWED_VISIBILITY:
            raise ValidationAppError(f"Unsupported visibility: {visibility!r}")
        if trust_class not in _ALLOWED_TRUST_CLASSES:
            raise ValidationAppError(f"Unsupported trust_class: {trust_class!r}")
        if version < 1:
            raise ValidationAppError(f"version must be >= 1, got {version}")

        normalized_body = normalize_unicode_nfc(content).strip()
        if not normalized_body:
            raise ValidationAppError("Document content cannot be empty")

        doc_hash = f"sha256:{content_sha256(normalized_body)}"
        effective_source_uri = source_uri or f"kb://{tenant_id}/{doc_id}"
        merged_meta = {
            **(metadata or {}),
            "chunk_size": chunk_size,
            "overlap": overlap,
        }

        # Check existing docs with same id or same source_uri for deduplication & versioning
        existing_doc: KnowledgeDocumentRecord | None = None
        try:
            existing_doc = await self._repo.get_knowledge_document(
                tenant_id, owner_id, doc_id
            )
        except ResourceNotFoundError:
            existing_doc = None

        if (
            not force
            and existing_doc is not None
            and existing_doc.content_hash == doc_hash
            and existing_doc.version == version
            and existing_doc.is_latest == is_latest
            and existing_doc.metadata.get("chunk_size") == chunk_size
        ):
            return IngestResult(
                document_id=doc_id,
                tenant_id=tenant_id,
                version=version,
                is_latest=is_latest,
                chunk_count=0,
                content_hash=doc_hash,
                skipped=True,
                superseded_doc_ids=[],
            )

        existing_docs = await self._repo.list_knowledge_documents(
            tenant_id, owner_id, namespace=namespace
        )
        superseded_ids: list[str] = []
        effective_is_latest = bool(is_latest)

        for other in existing_docs:
            if other.id == doc_id:
                continue
            if other.source_uri == effective_source_uri:
                if other.version > version and other.is_latest:
                    # A newer version already exists; keep incoming older version non-latest
                    effective_is_latest = False
                elif other.version < version and other.is_latest and effective_is_latest:
                    await self._repo.upsert_knowledge_document(
                        other.tenant_id,
                        other.owner_id,
                        other.model_copy(
                            update={"is_latest": False, "updated_at": utc_now()}
                        ),
                    )
                    superseded_ids.append(other.id)

        # Chunk & embed BEFORE persisting document/chunks
        spans = chunk_markdown(
            normalized_body, chunk_size=chunk_size, overlap=overlap
        )
        if not spans:
            raise ValidationAppError("Chunking produced zero chunks")

        embed_res = await self._embedder.embed_texts([s.content for s in spans])
        if len(embed_res.vectors) != len(spans):
            raise ValidationAppError(
                "Embedding count mismatch during document ingestion"
            )
        for vec in embed_res.vectors:
            if len(vec) != embed_res.dimensions:
                raise ValidationAppError(
                    f"Embedding dimension mismatch: expected {embed_res.dimensions}, got {len(vec)}"
                )

        doc_record = KnowledgeDocumentRecord(
            id=doc_id,
            tenant_id=tenant_id,
            owner_id=owner_id,
            namespace=namespace,
            visibility=visibility,
            source_uri=effective_source_uri,
            source_type=source_type,
            trust_class=trust_class,
            title=normalize_unicode_nfc(title),
            locale=locale,
            content_hash=doc_hash,
            version=version,
            is_latest=effective_is_latest,
            status="active",
            corpus_source=corpus_source,
            metadata=merged_meta,
        )
        await self._repo.upsert_knowledge_document(tenant_id, owner_id, doc_record)

        chunk_records = [
            KnowledgeChunkRecord(
                id=f"{doc_id}:v{version}:c{span.chunk_index}",
                document_id=doc_id,
                tenant_id=tenant_id,
                owner_id=owner_id,
                visibility=visibility,
                chunk_index=span.chunk_index,
                section=span.section,
                char_start=span.char_start,
                char_end=span.char_end,
                content=span.content,
                content_hash=span.content_hash,
                version=version,
                is_latest=effective_is_latest,
                embedding=vec,
                embedding_model=embed_res.model_id,
                embedding_dim=embed_res.dimensions,
                metadata={"token_estimate": span.token_estimate},
            )
            for span, vec in zip(spans, embed_res.vectors)
        ]
        count = await self._repo.upsert_knowledge_chunks(
            tenant_id, owner_id, doc_id, chunk_records
        )

        if self._cache is not None:
            await self._cache.invalidate_scope(tenant_id, bump_corpus=True)
            if visibility == "public" and tenant_id != "tenant-a":
                await self._cache.invalidate_scope("tenant-a", bump_corpus=True)

        return IngestResult(
            document_id=doc_id,
            tenant_id=tenant_id,
            version=version,
            is_latest=effective_is_latest,
            chunk_count=count,
            content_hash=doc_hash,
            skipped=False,
            superseded_doc_ids=superseded_ids,
        )

    async def ingest_markdown_file(
        self,
        path: str | Path,
        *,
        chunk_size: int = 450,
        overlap: int = 75,
        force: bool = False,
    ) -> IngestResult:
        file_path = Path(path)
        raw = file_path.read_text(encoding="utf-8")
        parsed = parse_markdown_frontmatter(raw, fallback_id=file_path.stem)
        return await self.ingest_document(
            tenant_id=parsed.tenant_id,
            owner_id=parsed.owner_id,
            doc_id=parsed.doc_id,
            title=parsed.title,
            content=parsed.body,
            namespace=parsed.namespace,
            visibility=parsed.visibility,
            source_uri=parsed.source_uri,
            source_type=parsed.source_type,
            trust_class=parsed.trust_class,
            locale=parsed.locale,
            version=parsed.version,
            is_latest=parsed.is_latest,
            corpus_source=parsed.corpus_source,
            metadata=parsed.metadata,
            chunk_size=chunk_size,
            overlap=overlap,
            force=force,
        )

    async def delete_document(
        self, tenant_id: str, user_id: str, doc_id: str
    ) -> bool:
        deleted = await self._repo.delete_knowledge_document(
            tenant_id, user_id, doc_id
        )
        if deleted and self._cache is not None:
            await self._cache.invalidate_scope(tenant_id, bump_corpus=True)
        return deleted
