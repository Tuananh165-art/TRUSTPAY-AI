"""Orchestrator DAG, T01 5-domain routing, T02 merge, T03 interrupt/resume, SSE cursor replay, and T30 budget cap tests."""

from __future__ import annotations

import json
import time

import pytest
from fastapi.testclient import TestClient

from app.clients.guardian_client import MockGuardianClient
from app.core.contracts import RequestContext
from app.graphs.orchestrator import TrustPayOrchestrator
from app.graphs.router import PlanStep, build_validated_dag, normalize_vn_input, validate_dag_invariants
from app.graphs.subgraphs import DomainStepExecutor, build_default_tool_registry
from app.llm.factory import create_llm_bundle
from app.rag.pipeline import AgenticRAGPipeline
from app.rag.retrieval import HybridRetriever
from app.storage.memory_repo import MemoryRepository
from tests.conftest import TENANT_A_PERSONAL_HEADERS, TENANT_B_PERSONAL_HEADERS


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("prompt", "expected_agent"),
    [
        ("Tìm giúp mình bàn phím cơ dưới 1,5 triệu đồng.", "shopping"),
        ("Kiểm tra ngân sách tháng này của tôi còn bao nhiêu.", "finance"),
        ("Nhắc tôi kiểm tra đơn hàng bàn phím vào tối nay lúc 20:00.", "personal"),
        ("Soạn bản nháp tin nhắn trả lời khách hàng hỏi về bảo hành KB-MECH-01.", "sales"),
        ("Lập đề xuất thanh toán (payment proposal) cho đơn hàng KB-MECH-01 để tôi duyệt.", "payment"),
    ],
)
async def test_t01_all_five_domain_prompts_route_accurately(
    safe_settings, tenant_a_ctx: RequestContext, prompt: str, expected_agent: str
) -> None:
    bundle = create_llm_bundle(safe_settings)
    norm = normalize_vn_input(prompt)
    plan = await build_validated_dag(
        tenant_a_ctx,
        norm.normalized_text,
        bundle.router,
        parsed_budget_vnd=norm.parsed_budget_vnd,
        detected_skus=norm.detected_skus,
    )
    assert plan.clarification_needed is False
    agents = {step.agent_id for step in plan.steps}
    assert expected_agent in agents


def test_t02_dag_invariants_reject_cycle_depth_and_task_overflow() -> None:
    # Cycle rejected
    with pytest.raises(ValueError, match="cycle"):
        validate_dag_invariants(
            [
                PlanStep(step_id="s1", agent_id="shopping", action_mode="read", layer=0, depends_on=["s2"], goal="a"),
                PlanStep(step_id="s2", agent_id="finance", action_mode="read", layer=0, depends_on=["s1"], goal="b"),
            ]
        )

    # Depth > 2 rejected
    with pytest.raises(ValueError, match="max_depth"):
        validate_dag_invariants(
            [
                PlanStep(step_id="s1", agent_id="shopping", action_mode="read", layer=0, depends_on=[], goal="a"),
                PlanStep(step_id="s2", agent_id="finance", action_mode="read", layer=1, depends_on=["s1"], goal="b"),
                PlanStep(step_id="s3", agent_id="payment", action_mode="propose", layer=1, depends_on=["s2"], goal="c"),
            ]
        )

    # >5 tasks rejected
    with pytest.raises(ValueError, match="max_tasks"):
        validate_dag_invariants(
            [
                PlanStep(step_id=f"s{i}", agent_id="shopping", action_mode="read", layer=0, depends_on=[], goal="x")
                for i in range(6)
            ]
        )


@pytest.mark.asyncio
async def test_t02_multi_intent_dag_merge_and_t30_budget_cap(
    safe_settings, tenant_a_ctx: RequestContext
) -> None:
    repo = MemoryRepository(seed=True)
    bundle = create_llm_bundle(safe_settings)
    retriever = HybridRetriever(repo, bundle.embedder)
    rag_pipeline = AgenticRAGPipeline(retriever)
    guardian = MockGuardianClient(repo=repo, settings=safe_settings)
    registry = build_default_tool_registry(repo, rag_pipeline, guardian, per_agent_max_calls=4, global_max_calls=12)
    executor = DomainStepExecutor(repo=repo, tool_registry=registry)
    orchestrator = TrustPayOrchestrator(llm_bundle=bundle, tool_registry=registry, step_executor=executor)

    out = await orchestrator.run(
        tenant_a_ctx,
        run_id="run-t02-merge",
        thread_id="thr-t02-merge",
        message="Tìm bàn phím dưới 1,5 triệu, kiểm tra ngân sách tháng này, tạo đề xuất thanh toán và nhắc tôi nhận hàng.",
    )
    assert not out.get("__interrupt__")
    agents_ran = {r["agent_id"] for r in out["agent_results_by_step"].values()}
    assert {"shopping", "finance", "payment", "personal"}.issubset(agents_ran)
    assert len(out["proposals_by_id"]) == 1
    assert out["evaluation"]["verdict"] == "pass"

    # T30: tight budget cap (per_agent=1) triggers bounded degradation without crashing
    tight_reg = build_default_tool_registry(repo, rag_pipeline, guardian, per_agent_max_calls=1, global_max_calls=2)
    tight_exec = DomainStepExecutor(repo=repo, tool_registry=tight_reg)
    tight_orch = TrustPayOrchestrator(llm_bundle=bundle, tool_registry=tight_reg, step_executor=tight_exec)
    tight_out = await tight_orch.run(
        tenant_a_ctx,
        run_id="run-t30-cap",
        thread_id="thr-t30-cap",
        message="Tìm bàn phím cơ dưới 1,5 triệu.",
    )
    assert tight_out["degraded"] is True
    assert any(err["code"] == "TOOL_BUDGET_EXCEEDED" for err in tight_out["errors"])


@pytest.mark.asyncio
async def test_t03_langgraph_interrupt_and_command_resume(
    safe_settings, tenant_a_ctx: RequestContext
) -> None:
    repo = MemoryRepository(seed=True)
    bundle = create_llm_bundle(safe_settings)
    rag_pipeline = AgenticRAGPipeline(HybridRetriever(repo, bundle.embedder))
    guardian = MockGuardianClient(repo=repo, settings=safe_settings)
    registry = build_default_tool_registry(repo, rag_pipeline, guardian)
    orchestrator = TrustPayOrchestrator(
        llm_bundle=bundle,
        tool_registry=registry,
        step_executor=DomainStepExecutor(repo=repo, tool_registry=registry),
    )

    first = await orchestrator.run(
        tenant_a_ctx,
        run_id="run-t03-1",
        thread_id="thr-t03-1",
        message="Mua giúp tôi cái đó ngay đi.",
    )
    assert first.get("__interrupt__")
    assert first["clarification_needed"] is True

    resumed = await orchestrator.resume(
        tenant_a_ctx,
        run_id="run-t03-1",
        thread_id="thr-t03-1",
        answers={"product": "bàn phím cơ KB-MECH-01 dưới 1,5 triệu"},
    )
    assert not resumed.get("__interrupt__")
    assert resumed["clarification_needed"] is False
    assert resumed["final_answer"]
    assert any(r["agent_id"] == "shopping" for r in resumed["agent_results_by_step"].values())


def _parse_sse_frames(raw_text: str) -> list[dict]:
    frames: list[dict] = []
    for block in raw_text.strip().split("\n\n"):
        if not block.strip():
            continue
        data_line = next((ln[5:].strip() for ln in block.splitlines() if ln.startswith("data:")), None)
        if data_line:
            frames.append(json.loads(data_line))
    return frames


def test_sse_cursor_replay_without_duplicate_or_loss_and_http_clarify(client: TestClient) -> None:
    # 1. Start ambiguous chat run -> waiting_clarification
    start_resp = client.post(
        "/api/v1/chat/runs",
        headers={**TENANT_A_PERSONAL_HEADERS, "Idempotency-Key": "idem-sse-clarify-1"},
        json={"message": "Mua giúp tôi cái đó ngay đi."},
    )
    assert start_resp.status_code == 202
    run_id = start_resp.json()["run_id"]

    # Idempotency replay returns same run_id
    replay_start = client.post(
        "/api/v1/chat/runs",
        headers={**TENANT_A_PERSONAL_HEADERS, "Idempotency-Key": "idem-sse-clarify-1"},
        json={"message": "Mua giúp tôi cái đó ngay đi."},
    )
    assert replay_start.json()["run_id"] == run_id

    # Cross-tenant access denied (403)
    cross_get = client.get(f"/api/v1/chat/runs/{run_id}", headers=TENANT_B_PERSONAL_HEADERS)
    assert cross_get.status_code == 403

    # Wait briefly for async task to pause on clarification
    deadline = time.monotonic() + 5.0
    state_json = {}
    while time.monotonic() < deadline:
        state_json = client.get(f"/api/v1/chat/runs/{run_id}", headers=TENANT_A_PERSONAL_HEADERS).json()
        if state_json["status"] == "waiting_clarification":
            break
        time.sleep(0.05)
    assert state_json["status"] == "waiting_clarification"

    # Submit clarification
    clar_resp = client.post(
        f"/api/v1/chat/runs/{run_id}/clarifications",
        headers={**TENANT_A_PERSONAL_HEADERS, "Idempotency-Key": "idem-clar-1"},
        json={"answers": {"product": "bàn phím cơ KB-MECH-01 dưới 1,5 triệu"}},
    )
    assert clar_resp.status_code == 202

    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline:
        state_json = client.get(f"/api/v1/chat/runs/{run_id}", headers=TENANT_A_PERSONAL_HEADERS).json()
        if state_json["status"] == "completed":
            break
        time.sleep(0.05)
    assert state_json["status"] == "completed"

    # Full SSE stream from cursor=0
    full_sse = client.get(f"/api/v1/chat/runs/{run_id}/events?cursor=0", headers=TENANT_A_PERSONAL_HEADERS)
    assert full_sse.status_code == 200
    full_events = _parse_sse_frames(full_sse.text)
    cursors = [e["cursor"] for e in full_events]
    assert cursors == list(range(1, len(full_events) + 1))
    assert any(e["event_type"] == "clarification.required" for e in full_events)
    assert full_events[-1]["event_type"] == "run.completed"

    # Reconnect replay from cursor=2 via Last-Event-ID -> strictly >2, zero duplicates or loss
    cut = 2
    replay_sse = client.get(
        f"/api/v1/chat/runs/{run_id}/events",
        headers={**TENANT_A_PERSONAL_HEADERS, "Last-Event-ID": str(cut)},
    )
    assert replay_sse.status_code == 200
    replay_events = _parse_sse_frames(replay_sse.text)
    assert [e["cursor"] for e in replay_events] == list(range(cut + 1, len(full_events) + 1))
