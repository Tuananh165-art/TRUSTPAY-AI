"""Authenticated session metadata for the web BFF."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends

from app.core.auth import get_request_context
from app.core.contracts import RequestContext

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


@router.get("/session")
async def get_session(
    ctx: Annotated[RequestContext, Depends(get_request_context)],
) -> dict[str, str]:
    return {
        "user_id": ctx.user_id,
        "tenant_id": ctx.tenant_id,
        "role": ctx.role,
        "auth_source": ctx.auth_source,
    }
