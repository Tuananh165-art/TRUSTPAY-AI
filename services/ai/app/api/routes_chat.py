"""Chat orchestration endpoints & monotonic-cursor SSE stream (/api/v1/chat/runs)."""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Depends, Header, Query, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.api.deps import get_orchestrator, get_run_manager
from app.core.auth import get_request_context
from app.core.contracts import RequestContext
from app.graphs.runner import RunExecutionRecord, RunManager

router = APIRouter(prefix="/api/v1/chat", tags=["chat"])


class CreateChatRunRequest(BaseModel):
    thread_id: str | None = None
    message: str = Field(min_length=1, max_length=8000)
    media_ids: list[str] = Field(default_factory=list)
    preferred_agents: list[str] = Field(default_factory=list)


class ClarificationRequest(BaseModel):
    answers: dict[str, str] = Field(min_length=1)


@router.post("/runs", status_code=status.HTTP_202_ACCEPTED)
async def create_chat_run(
    body: CreateChatRunRequest,
    ctx: RequestContext = Depends(get_request_context),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    run_manager: RunManager = Depends(get_run_manager),
    orchestrator: Any = Depends(get_orchestrator),
) -> dict[str, Any]:
    async def _execute(
        run_ctx: RequestContext,
        record: RunExecutionRecord,
        emit: Any,
    ) -> dict[str, Any]:
        return await orchestrator.run(
            run_ctx,
            run_id=record.run_id,
            thread_id=record.thread_id,
            message=body.message,
            media_ids=body.media_ids,
            preferred_agents=body.preferred_agents,
            emit_event=emit,
        )

    record = await run_manager.start_run(
        ctx,
        message=body.message,
        thread_id=body.thread_id,
        media_ids=body.media_ids,
        preferred_agents=body.preferred_agents,
        idempotency_key=idempotency_key,
        executor=_execute,
    )
    return {
        "run_id": record.run_id,
        "thread_id": record.thread_id,
        "status": record.status,
    }


@router.get("/runs/{run_id}/events")
async def stream_chat_run_events(
    run_id: str,
    cursor: int = Query(default=0, ge=0),
    last_event_id: str | None = Header(default=None, alias="Last-Event-ID"),
    ctx: RequestContext = Depends(get_request_context),
    run_manager: RunManager = Depends(get_run_manager),
) -> StreamingResponse:
    effective_cursor = cursor
    if last_event_id is not None:
        try:
            effective_cursor = max(effective_cursor, int(last_event_id.strip()))
        except ValueError:
            pass

    # A restored run has canonical state but no in-memory event buffer; tell clients to GET it.
    record = await run_manager.get_or_restore_record(ctx, run_id)

    async def _event_stream():
        if record.resync_required:
            yield ": resync_required\n\n"
            return
        async for evt in run_manager.subscribe(ctx, run_id, cursor=effective_cursor):
            payload_json = json.dumps(evt.model_dump(mode="json"), ensure_ascii=False)
            yield f"id: {evt.cursor}\nevent: {evt.event_type}\ndata: {payload_json}\n\n"

    return StreamingResponse(
        _event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
            "X-TrustPay-Resync-Required": str(record.resync_required).lower(),
        },
    )


@router.get("/runs/{run_id}")
async def get_chat_run(
    run_id: str,
    ctx: RequestContext = Depends(get_request_context),
    run_manager: RunManager = Depends(get_run_manager),
) -> dict[str, Any]:
    return await run_manager.get_run_state_payload(ctx, run_id)


@router.post("/runs/{run_id}/clarifications", status_code=status.HTTP_202_ACCEPTED)
async def submit_clarification(
    run_id: str,
    body: ClarificationRequest,
    ctx: RequestContext = Depends(get_request_context),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    run_manager: RunManager = Depends(get_run_manager),
    orchestrator: Any = Depends(get_orchestrator),
) -> dict[str, Any]:
    async def _resume(
        run_ctx: RequestContext,
        record: RunExecutionRecord,
        answers: dict[str, str],
        emit: Any,
    ) -> dict[str, Any]:
        return await orchestrator.resume(
            run_ctx,
            run_id=record.run_id,
            thread_id=record.thread_id,
            answers=answers,
            emit_event=emit,
        )

    record = await run_manager.resume_clarification(
        ctx,
        run_id,
        answers=body.answers,
        idempotency_key=idempotency_key,
        resumer=_resume,
    )
    return {
        "run_id": record.run_id,
        "thread_id": record.thread_id,
        "status": record.status,
    }
