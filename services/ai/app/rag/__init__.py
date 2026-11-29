"""Agentic RAG package: ingestion, reranking, Tavily public search, hybrid retrieval, and pipeline."""

from app.rag.ingestion import (
    ChunkSpan,
    IngestionService,
    IngestResult,
    ParsedMarkdownDocument,
    chunk_markdown,
    content_sha256,
    normalize_unicode_nfc,
    parse_markdown_frontmatter,
    strip_vi_accents,
)
from app.rag.pipeline import (
    AgenticRAGPipeline,
    RAGPipelineResult,
    RewrittenQuery,
    detect_prompt_injection,
    format_untrusted_evidence_xml,
    rewrite_query,
)
from app.rag.reranker import RerankedHit, Reranker, RerankMode
from app.rag.retrieval import HybridRetriever, RetrievalResponse, RetrieveMode
from app.rag.tavily_tool import (
    TavilyFirewallError,
    TavilyPublicSearchTool,
    TavilySearchItem,
    TavilySearchResponse,
    TrustClass,
    check_tavily_query_safety,
)

__all__ = [
    "AgenticRAGPipeline",
    "ChunkSpan",
    "HybridRetriever",
    "IngestResult",
    "IngestionService",
    "ParsedMarkdownDocument",
    "RAGPipelineResult",
    "RerankMode",
    "RerankedHit",
    "Reranker",
    "RetrievalResponse",
    "RetrieveMode",
    "RewrittenQuery",
    "TavilyFirewallError",
    "TavilyPublicSearchTool",
    "TavilySearchItem",
    "TavilySearchResponse",
    "TrustClass",
    "check_tavily_query_safety",
    "chunk_markdown",
    "content_sha256",
    "detect_prompt_injection",
    "format_untrusted_evidence_xml",
    "normalize_unicode_nfc",
    "parse_markdown_frontmatter",
    "rewrite_query",
    "strip_vi_accents",
]
