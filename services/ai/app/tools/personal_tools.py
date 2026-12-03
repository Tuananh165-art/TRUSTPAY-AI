"""Personal assistant domain tools (B03): tasks, drafts, confirmations, and idempotent reminders."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from zoneinfo import ZoneInfo

from app.core.contracts import AgentProposalRef, EvidenceRef, RequestContext
from app.core.errors import ValidationAppError
from app.storage.base import RepositoryPort, utc_now


def _parse_iso_to_utc(due_at_iso: str, tz_name: str = "Asia/Ho_Chi_Minh") -> datetime:
    cleaned = due_at_iso.strip().replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(cleaned)
    except ValueError as exc:
        raise ValidationAppError(f"Invalid ISO datetime: {due_at_iso!r}") from exc
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=ZoneInfo(tz_name))
    return dt.astimezone(timezone.utc)


async def list_tasks(ctx: RequestContext, repo: RepositoryPort) -> dict[str, Any]:
    """List tasks belonging strictly to caller (tenant_id, user_id)."""
    tasks = await repo.list_tasks(ctx.tenant_id, ctx.user_id)
    now_iso = utc_now().isoformat()
    evidence = [
        EvidenceRef(
            id=f"ev-task-{t.id}",
            source_type="task_record",
            source_uri=f"task://{t.tenant_id}/{t.id}",
            document_version=f"v{t.version}",
            span=f"status={t.status};due_at={t.due_at.isoformat() if t.due_at else 'none'}",
            retrieved_at=now_iso,
            trust_class="TRUSTED_INTERNAL",
            title=t.title,
            snippet=f"Công việc '{t.title}' ({t.status})",
        )
        for t in tasks
    ]
    return {
        "items": [t.model_dump(mode="json") for t in tasks],
        "count": len(tasks),
        "evidence": evidence,
    }


async def draft_task(
    ctx: RequestContext,
    repo: RepositoryPort,
    title: str,
    due_at_iso: str | None = None,
    tz: str = "Asia/Ho_Chi_Minh",
    *,
    description: str = "",
    source_order_id: str | None = None,
    idempotency_key: str | None = None,
) -> dict[str, Any]:
    """Create a DRAFT personal task (stored in UTC, tagged with display timezone)."""
    clean_title = title.strip()
    if not clean_title:
        raise ValidationAppError("Task title cannot be empty")
    due_dt = _parse_iso_to_utc(due_at_iso, tz) if due_at_iso else None
    task = await repo.draft_task(
        ctx.tenant_id,
        ctx.user_id,
        title=clean_title,
        description=description,
        due_at=due_dt,
        timezone=tz,
        source_order_id=source_order_id,
        idempotency_key=idempotency_key,
    )
    now_iso = utc_now().isoformat()
    ev = EvidenceRef(
        id=f"ev-task-{task.id}",
        source_type="task_record",
        source_uri=f"task://{task.tenant_id}/{task.id}",
        document_version=f"v{task.version}",
        span=f"status={task.status};tz={task.timezone}",
        retrieved_at=now_iso,
        trust_class="TRUSTED_INTERNAL",
        title=task.title,
        snippet=f"Bản nháp công việc '{task.title}' (v{task.version}).",
    )
    return {
        "task": task.model_dump(mode="json"),
        "evidence": [ev],
        "proposals": [
            AgentProposalRef(
                type="task_draft",
                resource_ref=task.id,
                version=task.version,
                requires_confirmation=True,
            )
        ],
    }


async def confirm_task(
    ctx: RequestContext,
    repo: RepositoryPort,
    task_id: str,
    expected_version: int,
    idempotency_key: str | None = None,
) -> dict[str, Any]:
    """Confirm a task draft exactly once using optimistic expected_version + Idempotency-Key."""
    task = await repo.confirm_task(
        ctx.tenant_id,
        ctx.user_id,
        task_id,
        expected_version=expected_version,
        idempotency_key=idempotency_key,
    )
    now_iso = utc_now().isoformat()
    ev = EvidenceRef(
        id=f"ev-task-confirm-{task.id}-v{task.version}",
        source_type="task_record",
        source_uri=f"task://{task.tenant_id}/{task.id}",
        document_version=f"v{task.version}",
        span=f"status={task.status}",
        retrieved_at=now_iso,
        trust_class="TRUSTED_INTERNAL",
        title=task.title,
        snippet=f"Công việc '{task.title}' đã xác nhận (v{task.version}).",
    )
    return {
        "task": task.model_dump(mode="json"),
        "evidence": [ev],
    }


async def list_reminders(ctx: RequestContext, repo: RepositoryPort) -> dict[str, Any]:
    """List reminders belonging strictly to caller (tenant_id, user_id)."""
    reminders = await repo.list_reminders(ctx.tenant_id, ctx.user_id)
    now_iso = utc_now().isoformat()
    evidence = [
        EvidenceRef(
            id=f"ev-rem-{r.id}",
            source_type="task_record",
            source_uri=f"reminder://{r.tenant_id}/{r.id}",
            document_version="v1",
            span=f"status={r.status};remind_at={r.remind_at.isoformat()}",
            retrieved_at=now_iso,
            trust_class="TRUSTED_INTERNAL",
            title=r.title,
            snippet=f"Nhắc lịch '{r.title}' lúc {r.remind_at.isoformat()} ({r.timezone}).",
        )
        for r in reminders
    ]
    return {
        "items": [r.model_dump(mode="json") for r in reminders],
        "count": len(reminders),
        "evidence": evidence,
    }


async def create_paid_order_reminder(
    ctx: RequestContext,
    repo: RepositoryPort,
    order_id: str,
    payment_id: str,
    due_at_iso: str | None = None,
    *,
    consent_confirmed: bool = False,
    tz: str = "Asia/Ho_Chi_Minh",
    title: str | None = None,
    idempotency_key: str | None = None,
) -> dict[str, Any]:
    """Create an idempotent reminder for a PAID order using business_key=paid_reminder:{order_id}:{payment_id}.

    Requires explicit consent and an ETA; if the ETA is missing, returns clarify_required (T03).
    """
    if not consent_confirmed:
        return {
            "status": "consent_required",
            "missing_fields": ["consent_confirmed"],
            "clarification_question_vi": "Bạn có đồng ý tạo lịch nhắc cho đơn hàng này không?",
            "reminder": None,
            "evidence": [],
        }
    if not due_at_iso or not str(due_at_iso).strip():
        return {
            "status": "clarify_required",
            "missing_fields": ["due_at_iso"],
            "clarification_question_vi": (
                "Bạn muốn đặt lịch nhắc nhận hàng / bảo hành cho đơn hàng "
                f"{order_id} vào ngày và giờ nào (giờ Việt Nam)?"
            ),
            "reminder": None,
            "evidence": [],
        }

    remind_at_utc = _parse_iso_to_utc(due_at_iso, tz)
    business_key = f"paid_reminder:{order_id}:{payment_id}"
    reminder_title = title or f"Kiểm tra nhận hàng & bảo hành đơn {order_id}"
    reminder = await repo.create_reminder(
        ctx.tenant_id,
        ctx.user_id,
        title=reminder_title,
        remind_at=remind_at_utc,
        timezone=tz,
        order_id=order_id,
        business_key=business_key,
        idempotency_key=idempotency_key,
    )
    now_iso = utc_now().isoformat()
    ev = EvidenceRef(
        id=f"ev-rem-{reminder.id}",
        source_type="task_record",
        source_uri=f"reminder://{reminder.tenant_id}/{reminder.id}",
        document_version="v1",
        span=f"business_key={business_key};remind_at={reminder.remind_at.isoformat()}",
        retrieved_at=now_iso,
        trust_class="TRUSTED_INTERNAL",
        title=reminder.title,
        snippet=(
            f"Đã tạo lịch nhắc '{reminder.title}' vào {reminder.remind_at.isoformat()} "
            f"(business_key={business_key})."
        ),
    )
    return {
        "status": "completed",
        "business_key": business_key,
        "reminder": reminder.model_dump(mode="json"),
        "evidence": [ev],
    }
