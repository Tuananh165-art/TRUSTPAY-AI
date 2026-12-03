"""Personal finance domain tools (B03): deterministic integer VND ledger, budget & affordability."""

from __future__ import annotations

import unicodedata
from typing import Any
from zoneinfo import ZoneInfo

from app.core.contracts import AgentFact, AgentProposalRef, EvidenceRef, RequestContext
from app.core.money import validate_vnd
from app.storage.base import RepositoryPort, utc_now


def _fold(text: str) -> str:
    nfd = unicodedata.normalize("NFD", text or "")
    return (
        "".join(ch for ch in nfd if unicodedata.category(ch) != "Mn")
        .replace("đ", "d")
        .replace("Đ", "D")
        .lower()
    )


async def get_ledger_summary(
    ctx: RequestContext,
    repo: RepositoryPort,
    month: str | None = None,
) -> dict[str, Any]:
    """Return deterministic integer VND monthly/category totals and explicit empty_ledger flag."""
    month_key = month or utc_now().astimezone(ZoneInfo(ctx.timezone)).strftime("%Y-%m")
    summary = await repo.get_finance_summary(
        ctx.tenant_id, ctx.user_id, month_key=month_key
    )
    entries = await repo.list_ledger_entries(
        ctx.tenant_id, ctx.user_id, month_key=summary.month_key
    )
    now_iso = utc_now().isoformat()
    ev = EvidenceRef(
        id=f"ev-fin-{ctx.user_id}-{summary.month_key}",
        source_type="ledger_entry",
        source_uri=f"ledger://{ctx.tenant_id}/{ctx.user_id}/{summary.month_key}",
        document_version="v1",
        span=(
            f"budget={summary.budget_vnd};spent={summary.spent_vnd};"
            f"reserved={summary.reserved_vnd};available={summary.available_vnd};"
            f"cap={summary.per_tx_cap_vnd};empty={summary.is_empty}"
        ),
        retrieved_at=now_iso,
        trust_class="TRUSTED_INTERNAL",
        title=f"Tổng hợp tài chính tháng {summary.month_key}",
        snippet=(
            "Chưa có dữ liệu sổ chi tiêu cho người dùng này."
            if summary.is_empty
            else (
                f"Ngân sách {summary.budget_vnd:,} VND, đã chi {summary.spent_vnd:,} VND, "
                f"đang giữ chỗ {summary.reserved_vnd:,} VND, khả dụng {summary.available_vnd:,} VND, "
                f"hạn mức mỗi giao dịch {summary.per_tx_cap_vnd:,} VND."
            )
        ),
    )

    facts = [
        AgentFact(key="budget_vnd", value=summary.budget_vnd, unit="VND", evidence_ids=[ev.id]),
        AgentFact(key="spent_vnd", value=summary.spent_vnd, unit="VND", evidence_ids=[ev.id]),
        AgentFact(key="reserved_vnd", value=summary.reserved_vnd, unit="VND", evidence_ids=[ev.id]),
        AgentFact(key="available_vnd", value=summary.available_vnd, unit="VND", evidence_ids=[ev.id]),
        AgentFact(key="per_tx_cap_vnd", value=summary.per_tx_cap_vnd, unit="VND", evidence_ids=[ev.id]),
        AgentFact(key="empty_ledger", value=summary.is_empty, unit="bool", evidence_ids=[ev.id]),
    ]

    return {
        "tenant_id": summary.tenant_id,
        "user_id": summary.user_id,
        "month_key": summary.month_key,
        "currency": "VND",
        "budget_vnd": summary.budget_vnd,
        "spent_vnd": summary.spent_vnd,
        "reserved_vnd": summary.reserved_vnd,
        "available_vnd": summary.available_vnd,
        "per_tx_cap_vnd": summary.per_tx_cap_vnd,
        "category_breakdown": summary.category_breakdown,
        "category_totals_vnd": summary.category_breakdown,
        "data_timestamp": summary.data_timestamp.isoformat(),
        "as_of": summary.data_timestamp.isoformat(),
        "empty_ledger": summary.is_empty,
        "is_empty_ledger": summary.is_empty,
        "entries": [e.model_dump(mode="json") for e in entries],
        "evidence": [ev],
        "facts": facts,
        "warnings": (
            ["Người dùng chưa có dữ liệu sổ chi tiêu / ngân sách; không ước lượng số dư."]
            if summary.is_empty
            else []
        ),
    }


async def get_budget(
    ctx: RequestContext,
    repo: RepositoryPort,
    month: str | None = None,
) -> dict[str, Any]:
    """Return authoritative budget snapshot for caller."""
    return await get_ledger_summary(ctx, repo, month=month)


async def calculate_affordability(
    ctx: RequestContext,
    repo: RepositoryPort,
    amount_vnd: int,
    per_tx_cap_vnd: int = 1_500_000,
    *,
    month: str | None = None,
) -> dict[str, Any]:
    """Pure deterministic check: available_vnd >= amount_vnd AND amount_vnd <= effective_per_tx_cap_vnd."""
    safe_amount = validate_vnd(amount_vnd, field_name="amount_vnd")
    safe_cap_arg = validate_vnd(per_tx_cap_vnd, field_name="per_tx_cap_vnd")
    ledger = await get_ledger_summary(ctx, repo, month=month)

    ev_id = ledger["evidence"][0].id
    if ledger["empty_ledger"]:
        return {
            "amount_vnd": safe_amount,
            "affordable": False,
            "verdict": "INSUFFICIENT_DATA",
            "reason_codes": ["EMPTY_LEDGER"],
            "available_vnd": 0,
            "per_tx_cap_vnd": 0,
            "remaining_after_vnd": 0,
            "empty_ledger": True,
            "evidence": ledger["evidence"],
            "facts": ledger["facts"],
        }

    stored_cap = int(ledger["per_tx_cap_vnd"])
    effective_cap = (
        min(stored_cap, safe_cap_arg) if stored_cap > 0 else safe_cap_arg
    )
    available = int(ledger["available_vnd"])

    reason_codes: list[str] = []
    if safe_amount > effective_cap:
        reason_codes.append("PER_TX_CAP_EXCEEDED")
    if safe_amount > available:
        reason_codes.append("BUDGET_EXCEEDED")

    if "PER_TX_CAP_EXCEEDED" in reason_codes:
        verdict = "EXCEEDS_PER_TX_CAP"
        affordable = False
    elif "BUDGET_EXCEEDED" in reason_codes:
        verdict = "EXCEEDS_AVAILABLE"
        affordable = False
    else:
        verdict = "AFFORDABLE"
        affordable = True
        reason_codes.append("WITHIN_BUDGET_AND_CAP")

    remaining_after = max(available - safe_amount, 0) if affordable else available
    facts = list(ledger["facts"]) + [
        AgentFact(key="proposed_amount_vnd", value=safe_amount, unit="VND", evidence_ids=[ev_id]),
        AgentFact(key="affordable", value=affordable, unit="bool", evidence_ids=[ev_id]),
        AgentFact(key="affordability_verdict", value=verdict, unit="enum", evidence_ids=[ev_id]),
    ]

    return {
        "amount_vnd": safe_amount,
        "affordable": affordable,
        "verdict": verdict,
        "reason_codes": reason_codes,
        "available_vnd": available,
        "per_tx_cap_vnd": effective_cap,
        "remaining_after_vnd": remaining_after,
        "empty_ledger": False,
        "evidence": ledger["evidence"],
        "facts": facts,
    }


def categorize_expense(description: str) -> dict[str, Any]:
    """Deterministically categorize a Vietnamese expense description."""
    folded = _fold(description)
    rules: list[tuple[str, tuple[str, ...]]] = [
        ("food_drink", ("an", "com", "ca phe", "tra sua", "nha hang", "bua trua", "do uong")),
        ("transport", ("grab", "taxi", "xang", "xe", "di lai", "ve tau", "may bay", "gui xe")),
        ("utilities", ("dien", "nuoc", "internet", "wifi", "cuoc", "dien thoai", "tien nha")),
        ("electronics_work", ("ban phim", "chuot", "laptop", "man hinh", "tai nghe", "thiet bi")),
        ("healthcare", ("thuoc", "benh vien", "kham", "nha khoa", "bao hiem y te")),
        ("education", ("sach", "khoa hoc", "hoc phi", "tai lieu")),
    ]
    for category, keywords in rules:
        if any(kw in folded for kw in keywords):
            return {"description": description, "category": category, "method": "deterministic_rules"}
    return {"description": description, "category": "other", "method": "deterministic_rules"}


async def draft_budget(
    ctx: RequestContext,
    repo: RepositoryPort,
    *,
    budget_vnd: int,
    per_tx_cap_vnd: int = 1_500_000,
    month: str | None = None,
) -> dict[str, Any]:
    """Propose a monthly budget configuration (PROPOSE only; requires user confirmation)."""
    safe_budget = validate_vnd(budget_vnd, field_name="budget_vnd")
    safe_cap = validate_vnd(per_tx_cap_vnd, field_name="per_tx_cap_vnd")
    current = await get_ledger_summary(ctx, repo, month=month)
    target_month = current["month_key"]
    return {
        "draft": {
            "tenant_id": ctx.tenant_id,
            "user_id": ctx.user_id,
            "month_key": target_month,
            "proposed_budget_vnd": safe_budget,
            "proposed_per_tx_cap_vnd": safe_cap,
            "current_spent_vnd": current["spent_vnd"],
            "current_reserved_vnd": current["reserved_vnd"],
            "projected_available_vnd": max(
                safe_budget - int(current["spent_vnd"]) - int(current["reserved_vnd"]), 0
            ),
            "requires_confirmation": True,
        },
        "proposals": [
            AgentProposalRef(
                type="memory_preference",
                resource_ref=f"budget-draft:{target_month}",
                version=1,
                requires_confirmation=True,
            )
        ],
        "evidence": current["evidence"],
    }
