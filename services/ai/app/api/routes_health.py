"""Liveness and readiness routes (/healthz, /readyz, /api/v1/healthz, /api/v1/readyz)."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends

from app.api.deps import get_cache, get_repo, get_settings_dep
from app.core.config import Settings
from app.storage.base import RepositoryPort
from app.storage.cache import VersionedCache
from app.storage.memory_repo import MemoryRepository
from app.storage.postgres_repo import PostgresRepository

router = APIRouter(tags=["health"])


def _health_payload() -> dict[str, Any]:
    return {
        "status": "ok",
        "service": "trustpay-ai",
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


async def _readiness_payload(
    settings: Settings,
    repo: RepositoryPort,
    cache: VersionedCache,
) -> dict[str, Any]:
    payment_mode_out = "sepay_sandbox" if settings.PAYMENT_MODE == "sandbox" else "mock"
    ai_mode_out = "live" if settings.AI_PROVIDER_MODE == "real" else "mock"
    effective_storage = (
        "postgres"
        if isinstance(repo, PostgresRepository)
        else "memory"
        if isinstance(repo, MemoryRepository)
        else "unknown"
    )
    degraded = False
    try:
        await repo.get_tenant("tenant-a")
    except Exception:
        storage_status = f"degraded:unavailable_{effective_storage}"
        degraded = True
    else:
        storage_status = (
            f"verified:{effective_storage}"
            if effective_storage == settings.STORAGE_BACKEND
            else f"degraded:configured_{settings.STORAGE_BACKEND}_effective_{effective_storage}"
        )
        degraded |= effective_storage != settings.STORAGE_BACKEND or effective_storage == "unknown"

    cache_configured = cache.backend != "memory"
    cache_verified = await cache.health_check() if cache_configured else False
    if cache_configured and not cache_verified:
        degraded = True

    deps: dict[str, str] = {
        "storage": storage_status,
        "cache": f"verified:{cache.backend}" if cache_verified else (
            f"degraded:{cache.backend}_unverified" if cache_configured else "memory_fallback"
        ),
        "guardian": "mock" if settings.PAYMENT_MODE == "mock" else "configured_unverified",
    }

    if settings.AI_PROVIDER_MODE == "real" and bool(settings.UPSTASH_REDIS_REST_URL.strip()) != bool(settings.UPSTASH_REDIS_REST_TOKEN.strip()):
        deps["upstash"] = "degraded:incomplete_config"
        degraded = True

    if settings.AI_PROVIDER_MODE == "real":
        for provider in ("deepseek", "gemini"):
            key = getattr(settings, f"{provider.upper()}_API_KEY")
            if key.strip():
                deps[provider] = "configured_unverified"
                degraded = True
            else:
                deps[provider] = "degraded_missing_key"
                degraded = True
        deps["llm_mode"] = "configured_unverified" if all(
            deps[name] == "configured_unverified" for name in ("deepseek", "gemini")
        ) else "degraded_missing_keys"
    else:
        deps.update(deepseek="not_active", gemini="not_active", llm_mode="mock")

    if not settings.ENABLE_TAVILY_SEARCH or settings.AI_PROVIDER_MODE != "real":
        deps["tavily"] = "disabled"
    elif not settings.TAVILY_API_KEY.strip():
        deps["tavily"] = "degraded_missing_key"
        degraded = True
    else:
        deps["tavily"] = "configured_unverified"
        degraded = True

    if not settings.LANGSMITH_TRACING:
        deps["langsmith"] = "disabled"
    elif not settings.LANGSMITH_API_KEY.strip():
        deps["langsmith"] = "degraded_missing_key"
        degraded = True
    else:
        deps["langsmith"] = "configured_unverified"
        degraded = True

    if settings.PAYMENT_MODE != "mock":
        degraded = True

    return {
        "status": "degraded" if degraded else "ready",
        "payment_mode": payment_mode_out,
        "ai_provider_mode": ai_mode_out,
        "storage_backend": effective_storage,
        "storage_backend_configured": settings.STORAGE_BACKEND,
        "degraded": degraded,
        "dependencies": deps,
        "presence": settings.startup_presence_report()["secrets_present"],
    }


@router.get("/healthz")
@router.get("/api/v1/healthz")
async def get_healthz() -> dict[str, Any]:
    return _health_payload()


@router.get("/readyz")
@router.get("/api/v1/readyz")
async def get_readyz(
    settings: Settings = Depends(get_settings_dep),
    repo: RepositoryPort = Depends(get_repo),
    cache: VersionedCache = Depends(get_cache),
) -> dict[str, Any]:
    return await _readiness_payload(settings, repo, cache)
