"""Typed LangGraph OrchestratorState with keyed merge reducers for parallel execution."""

from __future__ import annotations

from typing import Annotated, Any, TypedDict

from app.core.redaction import redact_value


def merge_dicts(
    left: dict[str, Any] | None,
    right: dict[str, Any] | None,
) -> dict[str, Any]:
    """Keyed merge reducer so parallel branches never overwrite sibling step results or evidence."""
    merged: dict[str, Any] = dict(left or {})
    if right:
        merged.update(right)
    return merged


def merge_unique_list(
    left: list[str] | None,
    right: list[str] | None,
) -> list[str]:
    """Order-preserving deduplicating list reducer."""
    seen: set[str] = set()
    out: list[str] = []
    for item in [*(left or []), *(right or [])]:
        if item not in seen:
            seen.add(item)
            out.append(item)
    return out


def merge_errors(
    left: list[dict[str, Any]] | None,
    right: list[dict[str, Any]] | None,
) -> list[dict[str, Any]]:
    """Append-only redacted error reducer."""
    combined = [*(left or []), *(right or [])]
    return [redact_value(err) for err in combined]


def merge_budget(
    left: dict[str, int] | None,
    right: dict[str, int] | None,
) -> dict[str, int]:
    """Keyed budget usage reducer (values keyed by step/phase name)."""
    merged: dict[str, int] = dict(left or {})
    if right:
        for k, v in right.items():
            merged[k] = max(merged.get(k, 0), int(v))
    return merged


class OrchestratorState(TypedDict, total=False):
    """Safe LangGraph state storing only refs and normalized artifacts — NEVER secrets or credentials."""

    request_id: str
    run_id: str
    user_id: str
    tenant_id: str
    session_id: str
    thread_id: str
    locale: str
    raw_input: str
    normalized_input: str
    parsed_budget_vnd: int | None
    media_refs: list[str]
    preferred_agents: list[str]
    intents: list[dict[str, Any]]
    plan_steps: list[dict[str, Any]]
    clarification_needed: bool
    clarification_prompt: str | None
    clarification_answer: dict[str, Any] | str | None
    agent_results_by_step: Annotated[dict[str, dict[str, Any]], merge_dicts]
    evidence_by_id: Annotated[dict[str, dict[str, Any]], merge_dicts]
    proposals_by_id: Annotated[dict[str, dict[str, Any]], merge_dicts]
    proposal_ids: Annotated[list[str], merge_unique_list]
    evaluation: dict[str, Any] | None
    final_answer: str | None
    degraded: bool
    budget_used: Annotated[dict[str, int], merge_budget]
    errors: Annotated[list[dict[str, Any]], merge_errors]
