"""Shared FastAPI dependency helpers reading initialized singletons from app.state."""

from __future__ import annotations

from typing import Any

from fastapi import Request

from app.core.config import Settings
from app.graphs.runner import RunManager
from app.storage.base import RepositoryPort
from app.storage.cache import VersionedCache
from app.tools.registry import ToolRegistry


def get_settings_dep(request: Request) -> Settings:
    return request.app.state.settings


def get_repo(request: Request) -> RepositoryPort:
    return request.app.state.repo


def get_cache(request: Request) -> VersionedCache:
    return request.app.state.cache


def get_rag_pipeline(request: Request) -> Any:
    return request.app.state.rag_pipeline


def get_ingestion_service(request: Request) -> Any:
    return request.app.state.ingestion_service


def get_memory_service(request: Request) -> Any:
    return request.app.state.memory_service


def get_guardian_client(request: Request) -> Any:
    return request.app.state.guardian_client


def get_sales_a2a_client(request: Request) -> Any:
    return request.app.state.sales_a2a_client


def get_tool_registry(request: Request) -> ToolRegistry:
    return request.app.state.tool_registry


def get_orchestrator(request: Request) -> Any:
    return request.app.state.orchestrator


def get_run_manager(request: Request) -> RunManager:
    return request.app.state.run_manager
