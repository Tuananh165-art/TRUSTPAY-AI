"""Consent-gated user memory endpoints with immediate cache invalidation (T28)."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel

from app.api.deps import get_memory_service
from app.core.auth import get_request_context
from app.core.contracts import RequestContext
from app.core.errors import ValidationAppError
from app.memory.service import MemoryScope, MemoryService
from app.storage.base import UserMemoryRecord

router = APIRouter(prefix="/api/v1/memory", tags=["memory"])

_SCOPE_MAP: dict[str, MemoryScope] = {
    "preference": "preference",
    "user_preference": "preference",
    "task_context": "task_context",
    "session": "task_context",
    "profile_fact": "profile_fact",
}


class CreateMemoryRequest(BaseModel):
    key: str | None = None
    memory_key: str | None = None
    value: Any = None
    memory_value: dict[str, Any] | None = None
    scope: Literal[
        "preference", "task_context", "profile_fact", "user_preference", "session"
    ] = "preference"
    consent_confirmed: bool | None = None
    consent_granted: bool | None = None
    ttl_days: int | None = None
    provenance: str = "user_explicit"


def _serialize_memory(mem: UserMemoryRecord) -> dict[str, Any]:
    raw_val = mem.memory_value.get("value") if isinstance(mem.memory_value, dict) and "value" in mem.memory_value and len(mem.memory_value) == 1 else mem.memory_value
    return {
        "id": mem.id,
        "tenant_id": mem.tenant_id,
        "user_id": mem.user_id,
        "key": mem.memory_key,
        "value": raw_val if isinstance(raw_val, str) else str(raw_val),
        "memory_key": mem.memory_key,
        "memory_value": mem.memory_value,
        "scope": mem.scope,
        "consent_recorded_at": mem.consent_recorded_at.isoformat(),
        "expires_at": mem.expires_at.isoformat() if mem.expires_at else None,
    }


@router.get("")
async def list_memories(
    scope: str | None = Query(default=None),
    ctx: RequestContext = Depends(get_request_context),
    memory_service: MemoryService = Depends(get_memory_service),
) -> dict[str, Any]:
    mapped_scope = _SCOPE_MAP.get(scope) if scope else None
    items = await memory_service.list_memories(ctx, scope=mapped_scope)
    return {"items": [_serialize_memory(m) for m in items]}


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_memory(
    body: CreateMemoryRequest,
    ctx: RequestContext = Depends(get_request_context),
    memory_service: MemoryService = Depends(get_memory_service),
) -> dict[str, Any]:
    consent = (
        body.consent_confirmed
        if body.consent_confirmed is not None
        else bool(body.consent_granted)
    )
    key = (body.memory_key or body.key or "").strip()
    if not key:
        raise ValidationAppError("Memory key is required")

    if body.memory_value is not None:
        val_dict = dict(body.memory_value)
    elif isinstance(body.value, dict):
        val_dict = dict(body.value)
    else:
        if body.value is None or str(body.value).strip() == "":
            raise ValidationAppError("Memory value is required")
        val_dict = {"value": str(body.value)}

    mapped_scope = _SCOPE_MAP.get(body.scope, "preference")
    stored = await memory_service.save_memory(
        ctx,
        scope=mapped_scope,
        memory_key=key,
        memory_value=val_dict,
        provenance=body.provenance,
        consent_confirmed=consent,
        ttl_days=body.ttl_days,
    )
    return _serialize_memory(stored)


@router.delete("/{memory_id}")
async def delete_memory_by_id(
    memory_id: str,
    ctx: RequestContext = Depends(get_request_context),
    memory_service: MemoryService = Depends(get_memory_service),
) -> dict[str, Any]:
    deleted_count = await memory_service.delete_memory(ctx, memory_id=memory_id)
    return {
        "deleted": deleted_count > 0,
        "resource_id": memory_id,
        "cache_invalidated": True,
    }


@router.delete("")
async def delete_memories(
    id: str | None = Query(default=None),
    ctx: RequestContext = Depends(get_request_context),
    memory_service: MemoryService = Depends(get_memory_service),
) -> dict[str, Any]:
    deleted_count = await memory_service.delete_memory(ctx, memory_id=id)
    return {
        "deleted": deleted_count > 0,
        "resource_id": id or "*",
        "cache_invalidated": True,
    }
