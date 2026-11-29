"""Liveness and readiness routes (/healthz, /readyz, /api/v1/healthz, /api/v1/readyz)."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends

from app.api.deps import get_cache, get_repo, get_settings_dep
from app.core.config import Settings
from app.storage.base import RepositoryPort
from app.storage.cache import VersionedCache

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

    deps: dict[str, str] = {
        "storage": f"ok:{settings.STORAGE_BACKEND}",
        "llm_mode": settings.AI_PROVIDER_MODE,
        "guardian": "mock" if settings.PAYMENT_MODE == "mock" else "configured",
        "cache": "redis" if (settings.REDIS_URL.strip() and not cache._redis_disabled) else "memory_fallback",
    }

    degraded = False
    try:
        await repo.get_tenant("tenant-a")
    except Exception:
        deps["storage"] = "degraded"
        degraded = True

    if settings.AI_PROVIDER_MODE == "real" and (
        not settings.DEEPSEEK_API_KEY.strip() or not settings.GEMINI_API_KEY.strip()
    ):
        deps["llm_mode"] = "degraded_missing_keys"
        degraded = True

    return {
        "status": "degraded" if degraded else "ready",
        "payment_mode": payment_mode_out,
        "ai_provider_mode": ai_mode_out,
        "storage_backend": settings.STORAGE_BACKEND,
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
