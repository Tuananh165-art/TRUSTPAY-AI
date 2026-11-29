"""Consent-gated long-term user memory service with immediate cache-invalidating deletion (T28)."""

from __future__ import annotations

import uuid
from datetime import timedelta
from typing import Any, Literal

from app.core.contracts import RequestContext
from app.core.errors import ValidationAppError
from app.storage.base import RepositoryPort, UserMemoryRecord, utc_now
from app.storage.cache import VersionedCache

MemoryScope = Literal["preference", "task_context", "profile_fact"]


class ConsentRequiredError(ValidationAppError):
    """Raised when attempting to persist user memory without explicit consent."""

    code = "CONSENT_REQUIRED"


class MemoryService:
    """Manages user-consented long-term preferences with strict tenant/user scoping and deletion."""

    def __init__(
        self,
        repo: RepositoryPort,
        cache: VersionedCache | None = None,
    ) -> None:
        self._repo = repo
        self._cache = cache

    async def save_memory(
        self,
        ctx: RequestContext,
        *,
        scope: MemoryScope,
        memory_key: str,
        memory_value: dict[str, Any],
        provenance: str = "user_explicit",
        consent_confirmed: bool = False,
        ttl_days: int | None = None,
        memory_id: str | None = None,
    ) -> UserMemoryRecord:
        """Persist a user memory ONLY when consent_confirmed=True; scopes strictly to RequestContext."""
        if not consent_confirmed:
            raise ConsentRequiredError(
                "Explicit user consent (consent_confirmed=True) is required to save memory",
                details={"scope": scope, "memory_key": memory_key},
            )
        clean_key = (memory_key or "").strip()
        if not clean_key:
            raise ValidationAppError("memory_key cannot be empty")

        now = utc_now()
        expires_at = (
            now + timedelta(days=max(1, int(ttl_days)))
            if ttl_days is not None
            else None
        )
        record = UserMemoryRecord(
            id=memory_id or f"mem-{uuid.uuid4().hex[:12]}",
            tenant_id=ctx.tenant_id,
            user_id=ctx.user_id,
            scope=scope,
            memory_key=clean_key,
            memory_value=dict(memory_value),
            provenance=provenance,
            consent_recorded_at=now,
            expires_at=expires_at,
        )
        stored = await self._repo.upsert_memory(ctx.tenant_id, ctx.user_id, record)
        if self._cache is not None:
            await self._cache.invalidate_scope(
                ctx.tenant_id, scope=f"memory:{ctx.user_id}", bump_corpus=True
            )
        return stored

    async def list_memories(
        self,
        ctx: RequestContext,
        *,
        scope: MemoryScope | None = None,
    ) -> list[UserMemoryRecord]:
        """List active, non-expired, non-deleted memories belonging strictly to ctx.tenant_id + ctx.user_id."""
        return await self._repo.list_memories(
            ctx.tenant_id, ctx.user_id, scope=scope
        )

    async def delete_memory(
        self,
        ctx: RequestContext,
        memory_id: str | None = None,
    ) -> int:
        """Delete one or all user memories and immediately invalidate user cache scopes (T28)."""
        deleted_count = await self._repo.delete_memory(
            ctx.tenant_id, ctx.user_id, memory_id=memory_id
        )
        if self._cache is not None:
            await self._cache.invalidate_scope(
                ctx.tenant_id, scope=f"memory:{ctx.user_id}", bump_corpus=True
            )
            await self._cache.invalidate_scope(
                ctx.tenant_id, scope=f"user:{ctx.user_id}", bump_corpus=True
            )
            await self._cache.bump_version(
                ctx.tenant_id, scope="*", version_field="corpus_v"
            )
        return deleted_count
