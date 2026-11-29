"""Async RunManager decoupling LangGraph execution from HTTP SSE reconnect lifecycle."""

from __future__ import annotations

import asyncio
import copy
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, AsyncIterator, Awaitable, Callable, Literal

from app.core.contracts import AgentResult, EvidenceRef, PaymentProposal, RequestContext, SSEEvent
from app.core.errors import ConflictError, ForbiddenError, NotFoundError, ValidationAppError
from app.core.redaction import redact_value
from app.storage.base import AgentRunRecord, RepositoryPort

RunStatus = Literal["running", "waiting_clarification", "completed", "failed"]


@dataclass
class RunExecutionRecord:
    run_id: str
    thread_id: str
    request_id: str
    tenant_id: str
    user_id: str
    session_id: str
    status: RunStatus = "running"
    final_answer_vi: str | None = None
    degraded: bool = False
    clarification_prompt: str | None = None
    agent_results: list[dict[str, Any]] = field(default_factory=list)
    citations: list[dict[str, Any]] = field(default_factory=list)
    proposals: list[dict[str, Any]] = field(default_factory=list)
    events: list[SSEEvent] = field(default_factory=list)
    condition: asyncio.Condition = field(default_factory=asyncio.Condition)
    task: asyncio.Task[None] | None = None
    idempotency_keys: dict[str, dict[str, Any]] = field(default_factory=dict)


class RunManager:
    """Manages async orchestrated runs and monotonic-cursor lossless SSE replay/streaming."""

    def __init__(self, repo: RepositoryPort) -> None:
        self._repo = repo
        self._runs: dict[str, RunExecutionRecord] = {}
        self._idempotency: dict[tuple[str, str, str], str] = {}
        self._lock = asyncio.Lock()

    async def emit_event(
        self,
        run_id: str,
        event_type: Literal[
            "run.started",
            "agent.started",
            "agent.completed",
            "evidence.ready",
            "clarification.required",
            "proposal.ready",
            "approval.required",
            "payment.pending",
            "payment.paid",
            "payment.denied",
            "payment.unknown",
            "evaluation.completed",
            "run.completed",
            "run.failed",
        ],
        *,
        agent_id: Literal[
            "shopping",
            "personal",
            "sales",
            "finance",
            "payment",
            "orchestrator",
            "evaluator",
        ]
        | None = None,
        step_id: str | None = None,
        payload: dict[str, Any] | None = None,
    ) -> SSEEvent:
        record = self._runs.get(run_id)
        if record is None:
            raise NotFoundError(f"Run not found: {run_id}")

        async with record.condition:
            next_cursor = len(record.events) + 1
            safe_payload = redact_value(payload or {})
            if not isinstance(safe_payload, dict):
                safe_payload = {"value": safe_payload}
            event = SSEEvent(
                event_id=f"evt-{run_id[:8]}-{next_cursor}",
                cursor=next_cursor,
                run_id=run_id,
                event_type=event_type,
                timestamp=datetime.now(timezone.utc).isoformat(),
                agent_id=agent_id,
                step_id=step_id,
                payload=safe_payload,
            )
            record.events.append(event)
            record.condition.notify_all()
            return event

    async def start_run(
        self,
        ctx: RequestContext,
        *,
        message: str,
        thread_id: str | None = None,
        media_ids: list[str] | None = None,
        preferred_agents: list[str] | None = None,
        idempotency_key: str | None = None,
        executor: Callable[
            [RequestContext, RunExecutionRecord, Callable[..., Awaitable[SSEEvent]]],
            Awaitable[dict[str, Any]],
        ],
    ) -> RunExecutionRecord:
        effective_thread_id = (thread_id or "").strip() or f"thr-{uuid.uuid4().hex[:12]}"

        async with self._lock:
            if idempotency_key:
                existing_run_id = self._idempotency.get((ctx.tenant_id, ctx.user_id, idempotency_key))
                if existing_run_id and existing_run_id in self._runs:
                    return self._runs[existing_run_id]

            db_run: AgentRunRecord = await self._repo.create_run(
                ctx.tenant_id,
                ctx.user_id,
                session_id=ctx.session_id,
                thread_id=effective_thread_id,
                request_id=ctx.request_id,
                intents=[],
            )
            record = RunExecutionRecord(
                run_id=db_run.id,
                thread_id=effective_thread_id,
                request_id=ctx.request_id,
                tenant_id=ctx.tenant_id,
                user_id=ctx.user_id,
                session_id=ctx.session_id,
                status="running",
            )
            self._runs[record.run_id] = record
            if idempotency_key:
                self._idempotency[(ctx.tenant_id, ctx.user_id, idempotency_key)] = record.run_id

        async def _runner() -> None:
            try:
                await self._repo.update_run(
                    ctx.tenant_id, ctx.user_id, record.run_id, status="running"
                )
                await self.emit_event(
                    record.run_id,
                    "run.started",
                    agent_id="orchestrator",
                    payload={
                        "thread_id": record.thread_id,
                        "message_preview": message[:160],
                        "media_count": len(media_ids or []),
                    },
                )
                result_state = await executor(ctx, record, self._bound_emitter(record.run_id))
                await self._apply_graph_output(ctx, record, result_state)
            except Exception as exc:
                await self._mark_failed(ctx, record, exc)

        record.task = asyncio.create_task(_runner(), name=f"run-{record.run_id}")
        return record

    async def resume_clarification(
        self,
        ctx: RequestContext,
        run_id: str,
        *,
        answers: dict[str, str],
        idempotency_key: str | None = None,
        resumer: Callable[
            [RequestContext, RunExecutionRecord, dict[str, str], Callable[..., Awaitable[SSEEvent]]],
            Awaitable[dict[str, Any]],
        ],
    ) -> RunExecutionRecord:
        record = self.get_authorized_record(ctx, run_id)

        if idempotency_key and idempotency_key in record.idempotency_keys:
            return record

        if record.status != "waiting_clarification":
            raise ConflictError(
                f"Run '{run_id}' is not waiting for clarification (status={record.status})",
                details={"run_id": run_id, "status": record.status},
            )
        if not answers:
            raise ValidationAppError("Clarification answers must not be empty")

        async with record.condition:
            record.status = "running"
            record.clarification_prompt = None
            if idempotency_key:
                record.idempotency_keys[idempotency_key] = dict(answers)
            record.condition.notify_all()

        await self._repo.update_run(ctx.tenant_id, ctx.user_id, run_id, status="running")

        async def _resume_runner() -> None:
            try:
                result_state = await resumer(ctx, record, answers, self._bound_emitter(record.run_id))
                await self._apply_graph_output(ctx, record, result_state)
            except Exception as exc:
                await self._mark_failed(ctx, record, exc)

        record.task = asyncio.create_task(_resume_runner(), name=f"run-resume-{record.run_id}")
        return record

    def _bound_emitter(self, run_id: str) -> Callable[..., Awaitable[SSEEvent]]:
        async def _emit(event_type: Any, **kwargs: Any) -> SSEEvent:
            return await self.emit_event(run_id, event_type, **kwargs)

        return _emit

    async def _apply_graph_output(
        self,
        ctx: RequestContext,
        record: RunExecutionRecord,
        state: dict[str, Any],
    ) -> None:
        # Check for LangGraph interrupt payload
        interrupts = state.get("__interrupt__") if isinstance(state, dict) else None
        if interrupts or state.get("clarification_needed"):
            prompt_text = state.get("clarification_prompt")
            if not prompt_text and interrupts:
                first = interrupts[0]
                val = getattr(first, "value", first)
                if isinstance(val, dict):
                    prompt_text = str(val.get("question") or val.get("prompt") or val)
                else:
                    prompt_text = str(val)
            prompt_text = prompt_text or "Vui lòng cung cấp thêm thông tin để tiếp tục."

            async with record.condition:
                record.status = "waiting_clarification"
                record.clarification_prompt = prompt_text
                record.degraded = bool(state.get("degraded", False))
                record.condition.notify_all()

            await self._repo.update_run(
                ctx.tenant_id,
                ctx.user_id,
                record.run_id,
                status="clarification_required",
                last_event_seq=len(record.events),
            )
            await self.emit_event(
                record.run_id,
                "clarification.required",
                agent_id="orchestrator",
                payload={"question_vi": prompt_text, "thread_id": record.thread_id},
            )
            return

        agent_results = list((state.get("agent_results_by_step") or {}).values())
        citations = list((state.get("evidence_by_id") or {}).values())
        proposals = list((state.get("proposals_by_id") or {}).values())
        final_answer = state.get("final_answer")
        degraded = bool(state.get("degraded", False))

        async with record.condition:
            record.agent_results = copy.deepcopy(agent_results)
            record.citations = copy.deepcopy(citations)
            record.proposals = copy.deepcopy(proposals)
            record.final_answer_vi = final_answer
            record.degraded = degraded
            record.status = "completed"
            record.condition.notify_all()

        await self._repo.update_run(
            ctx.tenant_id,
            ctx.user_id,
            record.run_id,
            status="degraded" if degraded else "completed",
            last_event_seq=len(record.events) + 1,
        )
        await self.emit_event(
            record.run_id,
            "run.completed",
            agent_id="orchestrator",
            payload={
                "status": "completed",
                "degraded": degraded,
                "agent_count": len(agent_results),
                "citation_count": len(citations),
                "proposal_count": len(proposals),
                "final_answer_vi": record.final_answer_vi,
            },
        )

    async def _mark_failed(
        self,
        ctx: RequestContext,
        record: RunExecutionRecord,
        exc: Exception,
    ) -> None:
        err_code = getattr(exc, "code", type(exc).__name__)
        safe_msg = str(redact_value(str(exc))) or "Run execution failed"
        async with record.condition:
            record.status = "failed"
            record.degraded = True
            record.condition.notify_all()
        try:
            await self._repo.update_run(
                ctx.tenant_id,
                ctx.user_id,
                record.run_id,
                status="failed",
                last_event_seq=len(record.events) + 1,
                error_code=err_code,
                error_message=safe_msg[:300],
            )
        except Exception:
            pass
        await self.emit_event(
            record.run_id,
            "run.failed",
            agent_id="orchestrator",
            payload={"code": err_code, "message": safe_msg[:300]},
        )

    def get_authorized_record(self, ctx: RequestContext, run_id: str) -> RunExecutionRecord:
        record = self._runs.get(run_id)
        if record is None:
            raise NotFoundError(f"Chat run not found: {run_id}")
        if record.tenant_id != ctx.tenant_id or (
            record.user_id != ctx.user_id and ctx.role not in {"reviewer", "service"}
        ):
            raise ForbiddenError(
                "Cross-tenant or unauthorized run access denied",
                details={"run_id": run_id},
            )
        return record

    async def get_run_state_payload(
        self, ctx: RequestContext, run_id: str
    ) -> dict[str, Any]:
        record = self.get_authorized_record(ctx, run_id)
        async with record.condition:
            return {
                "run_id": record.run_id,
                "thread_id": record.thread_id,
                "status": record.status,
                "final_answer_vi": record.final_answer_vi,
                "degraded": record.degraded,
                "clarification_prompt": record.clarification_prompt,
                "agent_results": [
                    AgentResult.model_validate(r).model_dump(mode="json")
                    for r in record.agent_results
                ],
                "citations": [
                    EvidenceRef.model_validate(c).model_dump(mode="json")
                    for c in record.citations
                ],
                "proposals": [
                    PaymentProposal.model_validate(p).model_dump(mode="json")
                    for p in record.proposals
                ],
            }

    async def subscribe(
        self,
        ctx: RequestContext,
        run_id: str,
        *,
        cursor: int = 0,
        heartbeat_s: float = 15.0,
    ) -> AsyncIterator[SSEEvent]:
        """Replay events with event.cursor > cursor and stream live events without loss or duplicates."""
        record = self.get_authorized_record(ctx, run_id)
        next_idx = max(0, cursor)

        while True:
            async with record.condition:
                while next_idx >= len(record.events):
                    if record.status in {"completed", "failed", "waiting_clarification"}:
                        return
                    try:
                        await asyncio.wait_for(record.condition.wait(), timeout=heartbeat_s)
                    except asyncio.TimeoutError:
                        # Re-check loop condition; caller handles stream timeout if needed
                        if record.status in {"completed", "failed", "waiting_clarification"}:
                            return
                batch = list(record.events[next_idx:])
                next_idx = len(record.events)

            for event in batch:
                if event.cursor > cursor:
                    yield event
                if event.event_type in {"run.completed", "run.failed"}:
                    return
                if event.event_type == "clarification.required":
                    async with record.condition:
                        still_waiting = (
                            record.status == "waiting_clarification"
                            and next_idx >= len(record.events)
                        )
                    if still_waiting:
                        return
