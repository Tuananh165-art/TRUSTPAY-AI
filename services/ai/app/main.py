"""FastAPI application entrypoint for TrustPay AI (M1 + M2 Agent Platform)."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from typing import AsyncIterator

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import (
    routes_auth,
    routes_chat,
    routes_commerce,
    routes_guardian_proxy,
    routes_health,
    routes_knowledge,
    routes_media,
    routes_memory,
    routes_personal_finance,
)
from app.clients.guardian_client import GuardianClient, HttpGuardianClient, MockGuardianClient
from app.clients.sales_a2a_client import SalesA2AClient
from app.core.config import Settings, get_settings
from app.core.errors import register_exception_handlers
from app.core.telemetry import get_logger, log_event
from app.graphs.orchestrator import TrustPayOrchestrator
from app.graphs.postgres_checkpoint import PostgresCheckpointSaver
from app.graphs.runner import RunManager
from app.graphs.subgraphs import DomainStepExecutor, build_default_tool_registry
from app.llm.factory import create_llm_bundle
from app.media.ocr import InvoiceOCRService
from app.media.qr import VietQRParser
from app.media.stt import VietnameseSTTService
from app.media.storage import PrivateMediaStorage
from app.memory.service import MemoryService
from app.rag.ingestion import IngestionService
from app.rag.pipeline import AgenticRAGPipeline
from app.rag.reranker import Reranker
from app.rag.retrieval import HybridRetriever
from app.rag.tavily_tool import TavilyPublicSearchTool
from app.storage.base import RepositoryPort
from app.storage.cache import VersionedCache
from app.storage.upstash import UpstashRestClient
from app.storage.memory_repo import MemoryRepository
from app.storage.postgres_repo import PostgresRepository

_LOGGER = get_logger("trustpay.ai.main")
_REPO_ROOT = Path(__file__).resolve().parents[3]


def _build_repository(settings: Settings) -> RepositoryPort:
    if settings.STORAGE_BACKEND == "postgres" and settings.DATABASE_URL.strip():
        media_storage = (
            PrivateMediaStorage(settings)
            if settings.SUPABASE_URL and settings.SUPABASE_SERVICE_ROLE_KEY else None
        )
        return PostgresRepository(settings.DATABASE_URL, media_storage=media_storage)
    return MemoryRepository(seed=True)


def _build_guardian_client(settings: Settings, repo: RepositoryPort) -> GuardianClient:
    if settings.PAYMENT_MODE == "mock":
        return MockGuardianClient(repo=repo, settings=settings)
    return HttpGuardianClient(settings=settings)


def init_app_state(app: FastAPI, settings: Settings | None = None) -> None:
    """Initialize all core singletons onto app.state cleanly without leaking secrets."""
    cfg = settings or get_settings()
    cfg.assert_safe_startup()

    repo = _build_repository(cfg)
    if cfg.AI_PROVIDER_MODE == "real" and cfg.UPSTASH_REDIS_REST_URL and cfg.UPSTASH_REDIS_REST_TOKEN:
        cache = VersionedCache("upstash-rest", redis_client=UpstashRestClient(
            cfg.UPSTASH_REDIS_REST_URL, cfg.UPSTASH_REDIS_REST_TOKEN), backend="upstash_rest")
    else:
        cache = VersionedCache(cfg.REDIS_URL)
    llm_bundle = create_llm_bundle(cfg)
    reranker = Reranker(mode="auto", settings=cfg)
    retriever = HybridRetriever(repo, llm_bundle.embedder, reranker, cache)
    tavily_tool = None
    if cfg.AI_PROVIDER_MODE == "real" and cfg.ENABLE_TAVILY_SEARCH and cfg.TAVILY_API_KEY.strip():
        tavily_tool = TavilyPublicSearchTool(api_key=cfg.TAVILY_API_KEY, cache=cache)
    rag_pipeline = AgenticRAGPipeline(retriever, tavily_tool)
    ingestion_service = IngestionService(repo, llm_bundle.embedder, cache)
    memory_service = MemoryService(repo, cache)
    sales_a2a_client = SalesA2AClient(settings=cfg)
    guardian_client = _build_guardian_client(cfg, repo)

    tool_registry = build_default_tool_registry(repo, rag_pipeline, guardian_client)
    step_executor = DomainStepExecutor(
        repo=repo,
        tool_registry=tool_registry,
        sales_a2a_client=sales_a2a_client,
        memory_service=memory_service,
        rag_pipeline=rag_pipeline,
    )
    orchestrator = TrustPayOrchestrator(
        llm_bundle=llm_bundle,
        tool_registry=tool_registry,
        step_executor=step_executor,
        checkpointer=(PostgresCheckpointSaver(repo) if isinstance(repo, PostgresRepository) else None),
    )
    run_manager = RunManager(repo, orchestrator=orchestrator)

    app.state.settings = cfg
    app.state.repo = repo
    app.state.cache = cache
    app.state.llm_bundle = llm_bundle
    app.state.tavily_tool = tavily_tool
    app.state.rag_pipeline = rag_pipeline
    app.state.ingestion_service = ingestion_service
    app.state.memory_service = memory_service
    app.state.sales_a2a_client = sales_a2a_client
    app.state.guardian_client = guardian_client
    app.state.tool_registry = tool_registry
    app.state.orchestrator = orchestrator
    app.state.run_manager = run_manager
    app.state.stt_service = VietnameseSTTService(cfg)
    app.state.ocr_service = InvoiceOCRService(cfg)
    app.state.qr_parser = VietQRParser()


async def _media_cleanup_loop(repo: PostgresRepository) -> None:
    while True:
        await asyncio.sleep(30)
        try:
            await repo.purge_expired_media()
        except Exception as exc:
            log_event(_LOGGER, 40, "media_cleanup_failed", error_type=type(exc).__name__)


@asynccontextmanager
async def _lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings: Settings = app.state.settings
    repo: RepositoryPort = app.state.repo
    cache: VersionedCache = app.state.cache
    ingestion: IngestionService = app.state.ingestion_service

    cleanup_task = None
    if isinstance(repo, PostgresRepository):
        await repo.open()
        if repo.media_storage is not None:
            await repo.purge_expired_media()
            cleanup_task = asyncio.create_task(_media_cleanup_loop(repo))
    elif isinstance(repo, MemoryRepository):
        corpus_dir = _REPO_ROOT / "data" / "corpus"
        if corpus_dir.exists():
            for md_file in sorted(corpus_dir.glob("*.md")):
                try:
                    await ingestion.ingest_markdown_file(md_file)
                except Exception as exc:
                    log_event(
                        _LOGGER,
                        30,
                        "startup_corpus_ingest_warning",
                        file=md_file.name,
                        error_type=type(exc).__name__,
                    )

    log_event(
        _LOGGER,
        20,
        "trustpay_ai_started",
        report=settings.startup_presence_report(),
    )
    try:
        yield
    finally:
        if cleanup_task is not None:
            cleanup_task.cancel()
            with suppress(asyncio.CancelledError):
                await cleanup_task
        await cache.close()
        if isinstance(repo, PostgresRepository):
            await repo.close()


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create and configure the TrustPay AI FastAPI application."""
    app = FastAPI(
        title="TRUSTPAY-AI Service",
        version="1.0.0",
        description="TrustPay AI M1 + M2 Agent Platform, Agentic RAG, Domain Assistants, and Guardian Seam",
        lifespan=_lifespan,
    )

    init_app_state(app, settings=settings)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://localhost:3000",
            "http://127.0.0.1:3000",
        ],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    register_exception_handlers(app)

    app.include_router(routes_auth.router)
    app.include_router(routes_health.router)
    app.include_router(routes_chat.router)
    app.include_router(routes_knowledge.router)
    app.include_router(routes_memory.router)
    app.include_router(routes_commerce.router)
    app.include_router(routes_personal_finance.router)
    app.include_router(routes_guardian_proxy.router)
    app.include_router(routes_media.router)

    return app


app = create_app()
