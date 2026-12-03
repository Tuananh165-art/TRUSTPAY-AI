"""FastAPI domain routes for Personal Assistant & Personal Finance (tasks, reminders, summary)."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, Query, Request, Response, status
from pydantic import BaseModel, Field

from app.core.auth import get_request_context
from app.core.contracts import RequestContext
from app.core.errors import ValidationAppError
from app.storage.base import ReminderRecord, RepositoryPort, TaskRecord
from app.storage.memory_repo import MemoryRepository
from app.tools import finance_tools, personal_tools

router = APIRouter(prefix="/api/v1", tags=["personal", "finance"])


def _get_repo(request: Request) -> RepositoryPort:
    repo = getattr(request.app.state, "repo", None)
    if repo is None:
        repo = MemoryRepository()
        request.app.state.repo = repo
    return repo


class CreateTaskDraftPayload(BaseModel):
    title: str = Field(min_length=1)
    due_at: str | None = None
    timezone: str = Field(default="Asia/Ho_Chi_Minh")
    description: str = ""
    source_order_id: str | None = None


class ConfirmTaskPayload(BaseModel):
    expected_version: int = Field(ge=1)


class CreateReminderPayload(BaseModel):
    title: str = Field(min_length=1)
    remind_at: str | None = None
    timezone: str = Field(default="Asia/Ho_Chi_Minh")
    task_id: str | None = None
    order_ref: str | None = None
    payment_id: str | None = None
    consent_confirmed: bool = False


def _serialize_task(task: TaskRecord) -> dict[str, Any]:
    data = task.model_dump(mode="json")
    data["task_id"] = task.id
    return data


def _serialize_reminder(rem: ReminderRecord) -> dict[str, Any]:
    data = rem.model_dump(mode="json")
    data["reminder_id"] = rem.id
    data["order_ref"] = rem.order_id
    return data


@router.get("/tasks")
async def list_tasks(
    request: Request,
    ctx: Annotated[RequestContext, Depends(get_request_context)],
) -> dict[str, Any]:
    repo = _get_repo(request)
    tasks = await repo.list_tasks(ctx.tenant_id, ctx.user_id)
    return {"items": [_serialize_task(t) for t in tasks], "count": len(tasks)}


@router.post("/tasks/drafts", status_code=status.HTTP_201_CREATED)
async def create_task_draft(
    request: Request,
    payload: CreateTaskDraftPayload,
    ctx: Annotated[RequestContext, Depends(get_request_context)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> dict[str, Any]:
    repo = _get_repo(request)
    result = await personal_tools.draft_task(
        ctx,
        repo,
        payload.title,
        due_at_iso=payload.due_at,
        tz=payload.timezone,
        description=payload.description,
        source_order_id=payload.source_order_id,
        idempotency_key=idempotency_key,
    )
    task_dict = dict(result["task"])
    task_dict["task_id"] = task_dict["id"]
    return task_dict


@router.post("/tasks/{task_id}/confirm")
async def confirm_task(
    request: Request,
    task_id: str,
    payload: ConfirmTaskPayload,
    ctx: Annotated[RequestContext, Depends(get_request_context)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> dict[str, Any]:
    repo = _get_repo(request)
    result = await personal_tools.confirm_task(
        ctx,
        repo,
        task_id,
        expected_version=payload.expected_version,
        idempotency_key=idempotency_key,
    )
    task_dict = dict(result["task"])
    task_dict["task_id"] = task_dict["id"]
    return task_dict


@router.get("/reminders")
async def list_reminders(
    request: Request,
    ctx: Annotated[RequestContext, Depends(get_request_context)],
) -> dict[str, Any]:
    repo = _get_repo(request)
    reminders = await repo.list_reminders(ctx.tenant_id, ctx.user_id)
    return {"items": [_serialize_reminder(r) for r in reminders], "count": len(reminders)}


@router.post("/reminders", status_code=status.HTTP_201_CREATED)
async def create_reminder(
    request: Request,
    response: Response,
    payload: CreateReminderPayload,
    ctx: Annotated[RequestContext, Depends(get_request_context)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> dict[str, Any]:
    repo = _get_repo(request)
    if payload.order_ref and payload.payment_id:
        res = await personal_tools.create_paid_order_reminder(
            ctx,
            repo,
            order_id=payload.order_ref,
            payment_id=payload.payment_id,
            due_at_iso=payload.remind_at,
            consent_confirmed=payload.consent_confirmed,
            tz=payload.timezone,
            title=payload.title,
            idempotency_key=idempotency_key,
        )
        if res["status"] != "completed":
            response.status_code = status.HTTP_200_OK
            return res
        rem = dict(res["reminder"])
        rem["reminder_id"] = rem["id"]
        rem["order_ref"] = rem.get("order_id")
        return rem

    if not payload.remind_at:
        raise ValidationAppError("remind_at is required for a personal reminder")
    remind_at_utc = personal_tools._parse_iso_to_utc(payload.remind_at, payload.timezone)
    created = await repo.create_reminder(
        ctx.tenant_id,
        ctx.user_id,
        title=payload.title.strip(),
        remind_at=remind_at_utc,
        timezone=payload.timezone,
        task_id=payload.task_id,
        order_id=payload.order_ref,
        idempotency_key=idempotency_key,
    )
    return _serialize_reminder(created)


@router.get("/finance/summary")
async def get_finance_summary(
    request: Request,
    ctx: Annotated[RequestContext, Depends(get_request_context)],
    month: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}$"),
    proposed_amount_vnd: int | None = Query(default=None, ge=0),
) -> dict[str, Any]:
    repo = _get_repo(request)
    ledger = await finance_tools.get_ledger_summary(ctx, repo, month=month)

    affordability_verdict: str | None = None
    affordability_detail: dict[str, Any] | None = None
    if proposed_amount_vnd is not None:
        aff = await finance_tools.calculate_affordability(
            ctx, repo, proposed_amount_vnd, month=month
        )
        affordability_verdict = aff["verdict"]
        affordability_detail = {
            "amount_vnd": aff["amount_vnd"],
            "affordable": aff["affordable"],
            "verdict": aff["verdict"],
            "reason_codes": aff["reason_codes"],
            "remaining_after_vnd": aff["remaining_after_vnd"],
        }

    return {
        "tenant_id": ledger["tenant_id"],
        "user_id": ledger["user_id"],
        "month_key": ledger["month_key"],
        "currency": "VND",
        "budget_vnd": ledger["budget_vnd"],
        "spent_vnd": ledger["spent_vnd"],
        "reserved_vnd": ledger["reserved_vnd"],
        "available_vnd": ledger["available_vnd"],
        "per_tx_cap_vnd": ledger["per_tx_cap_vnd"],
        "category_totals_vnd": ledger["category_totals_vnd"],
        "category_breakdown": ledger["category_breakdown"],
        "affordability_verdict": affordability_verdict,
        "affordability_detail": affordability_detail,
        "is_empty_ledger": ledger["is_empty_ledger"],
        "empty_ledger": ledger["empty_ledger"],
        "as_of": ledger["as_of"],
        "data_timestamp": ledger["data_timestamp"],
        "warnings": ledger["warnings"],
    }
