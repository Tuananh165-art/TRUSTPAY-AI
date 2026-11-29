"""Typed ToolRegistry with action classes, per-agent allowlists, budgets, and audit trail (T07, T30)."""

from __future__ import annotations

import asyncio
import inspect
import threading
import time
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, Literal

from pydantic import BaseModel, Field

from app.core.contracts import RequestContext
from app.core.errors import ForbiddenError, ValidationAppError
from app.core.redaction import redact_value
from app.core.telemetry import get_logger, log_event

ActionClass = Literal["READ", "PROPOSE", "CONFIRMED_WRITE"]
ALLOWED_ACTION_CLASSES: frozenset[str] = frozenset({"READ", "PROPOSE", "CONFIRMED_WRITE"})
FORBIDDEN_ACTION_CLASSES: frozenset[str] = frozenset({"PAYMENT_EXECUTE"})
VALID_AGENT_IDS: frozenset[str] = frozenset(
    {"shopping", "finance", "personal", "sales", "payment", "rag_faq", "orchestrator"}
)

_LOGGER = get_logger("trustpay.ai.tools.registry")


class ToolPermissionError(ForbiddenError):
    code = "TOOL_PERMISSION_DENIED"


class ToolBudgetExceededError(ValidationAppError):
    status_code = 429
    code = "TOOL_BUDGET_EXCEEDED"


class ToolAuditEntry(BaseModel):
    tool_name: str
    action_class: ActionClass
    agent_id: str
    request_id: str
    tenant_id: str
    user_id: str
    status: Literal["ok", "denied", "budget_exceeded", "timeout", "validation_error", "error"]
    latency_ms: int = Field(ge=0)
    args_preview: dict[str, Any] = Field(default_factory=dict)
    error_code: str | None = None
    timestamp: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


class ToolSpec(BaseModel):
    """Registered tool metadata and typed Pydantic schema."""

    model_config = {"arbitrary_types_allowed": True}

    name: str = Field(min_length=1)
    description: str = Field(min_length=1)
    action_class: ActionClass
    allowed_agents: frozenset[str]
    input_model: type[BaseModel]
    handler: Callable[..., Awaitable[Any] | Any]
    timeout_s: float = Field(default=10.0, gt=0.0, le=60.0)


class ToolBudgetTracker:
    """Enforces per-agent (max 4) and global run (max 12) tool invocation budgets (T30)."""

    def __init__(
        self,
        *,
        per_agent_max_calls: int = 4,
        global_max_calls: int = 12,
    ) -> None:
        self.per_agent_max_calls = max(1, per_agent_max_calls)
        self.global_max_calls = max(1, global_max_calls)
        self._lock = threading.Lock()
        self._by_agent: dict[str, int] = defaultdict(int)
        self._total: int = 0

    def check_and_consume(self, agent_id: str) -> None:
        with self._lock:
            if self._total >= self.global_max_calls:
                raise ToolBudgetExceededError(
                    f"Global run tool budget exhausted ({self._total}/{self.global_max_calls})",
                    details={"global_max_calls": self.global_max_calls, "total_calls": self._total},
                )
            agent_calls = self._by_agent[agent_id]
            if agent_calls >= self.per_agent_max_calls:
                raise ToolBudgetExceededError(
                    f"Agent '{agent_id}' tool budget exhausted ({agent_calls}/{self.per_agent_max_calls})",
                    details={
                        "agent_id": agent_id,
                        "per_agent_max_calls": self.per_agent_max_calls,
                        "agent_calls": agent_calls,
                    },
                )
            self._by_agent[agent_id] += 1
            self._total += 1

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {
                "total_calls": self._total,
                "global_max_calls": self.global_max_calls,
                "per_agent_max_calls": self.per_agent_max_calls,
                "by_agent": dict(self._by_agent),
            }


class ToolRegistry:
    """Central typed tool registry enforcing action classes, allowlists, budgets, and audit logs."""

    def __init__(
        self,
        *,
        per_agent_max_calls: int = 4,
        global_max_calls: int = 12,
    ) -> None:
        self._tools: dict[str, ToolSpec] = {}
        self._audit_log: list[ToolAuditEntry] = []
        self._audit_lock = threading.Lock()
        self.per_agent_max_calls = per_agent_max_calls
        self.global_max_calls = global_max_calls

    def new_budget_tracker(self) -> ToolBudgetTracker:
        return ToolBudgetTracker(
            per_agent_max_calls=self.per_agent_max_calls,
            global_max_calls=self.global_max_calls,
        )

    def register(
        self,
        *,
        name: str,
        description: str,
        action_class: str,
        allowed_agents: set[str] | frozenset[str] | list[str] | tuple[str, ...],
        input_model: type[BaseModel],
        handler: Callable[..., Awaitable[Any] | Any],
        timeout_s: float = 10.0,
    ) -> ToolSpec:
        """Register a typed tool. Explicitly forbids PAYMENT_EXECUTE action class."""
        normalized_class = str(action_class).strip().upper()
        if normalized_class in FORBIDDEN_ACTION_CLASSES:
            raise ValueError(
                f"Action class '{normalized_class}' is strictly forbidden in AI ToolRegistry (M3 Guardian only)"
            )
        if normalized_class not in ALLOWED_ACTION_CLASSES:
            raise ValueError(
                f"Unsupported action_class '{action_class}'. Allowed: {sorted(ALLOWED_ACTION_CLASSES)}"
            )

        agents_set = frozenset(str(a).strip() for a in allowed_agents if str(a).strip())
        if not agents_set:
            raise ValueError(f"Tool '{name}' must specify at least one allowed agent")
        unknown_agents = agents_set - VALID_AGENT_IDS
        if unknown_agents:
            raise ValueError(f"Tool '{name}' contains unknown agent IDs: {sorted(unknown_agents)}")

        spec = ToolSpec(
            name=name,
            description=description,
            action_class=normalized_class,  # type: ignore[arg-type]
            allowed_agents=agents_set,
            input_model=input_model,
            handler=handler,
            timeout_s=timeout_s,
        )
        self._tools[name] = spec
        return spec

    def get(self, name: str) -> ToolSpec | None:
        return self._tools.get(name)

    def list_for_agent(self, agent_id: str) -> list[ToolSpec]:
        return [
            spec for spec in self._tools.values() if agent_id in spec.allowed_agents
        ]

    def get_openai_tool_schemas(self, agent_id: str) -> list[dict[str, Any]]:
        schemas: list[dict[str, Any]] = []
        for spec in self.list_for_agent(agent_id):
            schemas.append(
                {
                    "type": "function",
                    "function": {
                        "name": spec.name,
                        "description": f"[{spec.action_class}] {spec.description}",
                        "parameters": spec.input_model.model_json_schema(),
                    },
                }
            )
        return schemas

    def _record_audit(self, entry: ToolAuditEntry) -> None:
        with self._audit_lock:
            self._audit_log.append(entry)
            if len(self._audit_log) > 2000:
                self._audit_log = self._audit_log[-1000:]
        log_event(
            _LOGGER,
            20 if entry.status == "ok" else 30,
            "tool_invocation",
            tool_name=entry.tool_name,
            action_class=entry.action_class,
            agent_id=entry.agent_id,
            request_id=entry.request_id,
            tenant_id=entry.tenant_id,
            status=entry.status,
            latency_ms=entry.latency_ms,
            error_code=entry.error_code,
        )

    def list_audit_entries(
        self,
        *,
        tenant_id: str | None = None,
        request_id: str | None = None,
        limit: int = 100,
    ) -> list[ToolAuditEntry]:
        with self._audit_lock:
            items = list(self._audit_log)
        if tenant_id is not None:
            items = [e for e in items if e.tenant_id == tenant_id]
        if request_id is not None:
            items = [e for e in items if e.request_id == request_id]
        return items[-max(1, limit) :]

    async def invoke(
        self,
        *,
        ctx: RequestContext,
        agent_id: str,
        tool_name: str,
        raw_args: dict[str, Any] | BaseModel | None = None,
        budget_tracker: ToolBudgetTracker | None = None,
    ) -> Any:
        """Validate allowlist, budget, and Pydantic input, inject RequestContext, and execute."""
        spec = self._tools.get(tool_name)
        if spec is None:
            raise ToolPermissionError(
                f"Tool '{tool_name}' is not registered",
                details={"tool_name": tool_name, "agent_id": agent_id},
            )

        args_dict = (
            raw_args.model_dump()
            if isinstance(raw_args, BaseModel)
            else dict(raw_args or {})
        )
        # Never accept client/LLM-supplied identity overrides in tool arguments
        for forbidden_identity_key in ("user_id", "tenant_id", "session_id", "role", "auth_source"):
            args_dict.pop(forbidden_identity_key, None)
        safe_preview = redact_value(args_dict)
        if not isinstance(safe_preview, dict):
            safe_preview = {"value": safe_preview}

        start = time.perf_counter()

        if agent_id not in spec.allowed_agents:
            elapsed = int((time.perf_counter() - start) * 1000)
            self._record_audit(
                ToolAuditEntry(
                    tool_name=tool_name,
                    action_class=spec.action_class,
                    agent_id=agent_id,
                    request_id=ctx.request_id,
                    tenant_id=ctx.tenant_id,
                    user_id=ctx.user_id,
                    status="denied",
                    latency_ms=elapsed,
                    args_preview=safe_preview,
                    error_code="TOOL_PERMISSION_DENIED",
                )
            )
            raise ToolPermissionError(
                f"Agent '{agent_id}' is not allowed to invoke tool '{tool_name}'",
                details={"tool_name": tool_name, "agent_id": agent_id},
            )

        if budget_tracker is not None:
            try:
                budget_tracker.check_and_consume(agent_id)
            except ToolBudgetExceededError as exc:
                elapsed = int((time.perf_counter() - start) * 1000)
                self._record_audit(
                    ToolAuditEntry(
                        tool_name=tool_name,
                        action_class=spec.action_class,
                        agent_id=agent_id,
                        request_id=ctx.request_id,
                        tenant_id=ctx.tenant_id,
                        user_id=ctx.user_id,
                        status="budget_exceeded",
                        latency_ms=elapsed,
                        args_preview=safe_preview,
                        error_code=exc.code,
                    )
                )
                raise

        try:
            validated_args = spec.input_model.model_validate(args_dict)
        except Exception as exc:
            elapsed = int((time.perf_counter() - start) * 1000)
            self._record_audit(
                ToolAuditEntry(
                    tool_name=tool_name,
                    action_class=spec.action_class,
                    agent_id=agent_id,
                    request_id=ctx.request_id,
                    tenant_id=ctx.tenant_id,
                    user_id=ctx.user_id,
                    status="validation_error",
                    latency_ms=elapsed,
                    args_preview=safe_preview,
                    error_code="VALIDATION_ERROR",
                )
            )
            raise ValidationAppError(
                f"Invalid arguments for tool '{tool_name}'",
                details={"tool_name": tool_name},
            ) from exc

        try:
            call_result = spec.handler(ctx, validated_args)
            if inspect.isawaitable(call_result):
                result = await asyncio.wait_for(call_result, timeout=spec.timeout_s)
            else:
                result = call_result
        except asyncio.TimeoutError as exc:
            elapsed = int((time.perf_counter() - start) * 1000)
            self._record_audit(
                ToolAuditEntry(
                    tool_name=tool_name,
                    action_class=spec.action_class,
                    agent_id=agent_id,
                    request_id=ctx.request_id,
                    tenant_id=ctx.tenant_id,
                    user_id=ctx.user_id,
                    status="timeout",
                    latency_ms=elapsed,
                    args_preview=safe_preview,
                    error_code="TOOL_TIMEOUT",
                )
            )
            raise ValidationAppError(
                f"Tool '{tool_name}' timed out after {spec.timeout_s}s",
                status_code=504,
                code="TOOL_TIMEOUT",
                details={"tool_name": tool_name},
            ) from exc
        except Exception as exc:
            elapsed = int((time.perf_counter() - start) * 1000)
            self._record_audit(
                ToolAuditEntry(
                    tool_name=tool_name,
                    action_class=spec.action_class,
                    agent_id=agent_id,
                    request_id=ctx.request_id,
                    tenant_id=ctx.tenant_id,
                    user_id=ctx.user_id,
                    status="error",
                    latency_ms=elapsed,
                    args_preview=safe_preview,
                    error_code=getattr(exc, "code", type(exc).__name__),
                )
            )
            raise

        elapsed = int((time.perf_counter() - start) * 1000)
        self._record_audit(
            ToolAuditEntry(
                tool_name=tool_name,
                action_class=spec.action_class,
                agent_id=agent_id,
                request_id=ctx.request_id,
                tenant_id=ctx.tenant_id,
                user_id=ctx.user_id,
                status="ok",
                latency_ms=elapsed,
                args_preview=safe_preview,
            )
        )
        return result
