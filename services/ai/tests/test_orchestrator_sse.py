"""Orchestrator DAG, T01 5-domain routing, T02 merge, T03 interrupt/resume, SSE cursor replay, and T30 budget cap tests."""

from __future__ import annotations

import json
import os
import secrets
import time
import uuid
from types import SimpleNamespace

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.conninfo import make_conninfo
from psycopg.sql import Literal, SQL

from app.clients.guardian_client import MockGuardianClient
from app.core.contracts import RequestContext
from app.core.errors import ForbiddenError
from app.graphs.orchestrator import TrustPayOrchestrator
from app.graphs.postgres_checkpoint import PostgresCheckpointSaver
from app.graphs.runner import RunManager
from app.api.routes_chat import get_chat_run, stream_chat_run_events
from app.graphs.router import PlanStep, build_validated_dag, normalize_vn_input, validate_dag_invariants
from app.graphs.subgraphs import DomainStepExecutor, build_default_tool_registry
from app.llm.factory import create_llm_bundle
from app.rag.pipeline import AgenticRAGPipeline
from app.rag.retrieval import HybridRetriever
from app.storage.memory_repo import MemoryRepository
from app.storage.postgres_repo import PostgresRepository
from tests.conftest import TENANT_A_PERSONAL_HEADERS, TENANT_B_PERSONAL_HEADERS


@pytest.mark.integration
@pytest.mark.asyncio
async def test_postgres_checkpoint_resume_after_restart(
    safe_settings, tenant_a_ctx: RequestContext
) -> None:
    admin_dsn = os.getenv("TRUSTPAY_TEST_ADMIN_DSN")
    if not admin_dsn:
        pytest.skip("TRUSTPAY_TEST_ADMIN_DSN is not configured")

    suffix = uuid.uuid4().hex[:12]
    tenant_id = f"tp-checkpoint-tenant-{suffix}"
    user_id = f"tp-checkpoint-user-{suffix}"
    thread_id = f"tp-checkpoint-thread-{suffix}"
    password = secrets.token_urlsafe(32)
    runtime_dsn = None
    first_repo = second_repo = third_repo = None
    with psycopg.connect(admin_dsn, autocommit=True) as admin:
        try:
            admin.execute(
                "INSERT INTO public.tenants (id, slug, name) VALUES (%s, %s, %s)",
                (tenant_id, tenant_id, "Synthetic checkpoint tenant"),
            )
            admin.execute(
                "INSERT INTO public.profiles (id, display_name) VALUES (%s, %s)",
                (user_id, "Synthetic checkpoint user"),
            )
            admin.execute(
                "INSERT INTO public.memberships (tenant_id, user_id, role, status) "
                "VALUES (%s, %s, 'personal', 'active')",
                (tenant_id, user_id),
            )
            admin.execute(
                SQL("ALTER ROLE trustpay_runtime PASSWORD {}").format(Literal(password))
            )
            runtime_dsn = make_conninfo(
                admin_dsn, user="trustpay_runtime", password=password
            )
            from app.main import create_app

            postgres_settings = safe_settings.model_copy(
                update={"STORAGE_BACKEND": "postgres", "DATABASE_URL": runtime_dsn}
            )
            configured_app = create_app(postgres_settings)
            assert isinstance(
                configured_app.state.orchestrator._checkpointer, PostgresCheckpointSaver
            )
            ctx = RequestContext(
                request_id=f"checkpoint-{suffix}",
                user_id=user_id,
                tenant_id=tenant_id,
                session_id=f"checkpoint-session-{suffix}",
                thread_id=thread_id,
                role="personal",
            )
            wrong_owner = ctx.model_copy(
                update={"request_id": f"other-{suffix}", "user_id": f"other-{user_id}"}
            )
            first_repo = PostgresRepository(runtime_dsn)
            await first_repo.open()
            first_saver = PostgresCheckpointSaver(first_repo)
            memory_repo = MemoryRepository(seed=True)
            bundle = create_llm_bundle(safe_settings)
            rag = AgenticRAGPipeline(HybridRetriever(memory_repo, bundle.embedder))
            guardian = MockGuardianClient(repo=memory_repo, settings=safe_settings)
            registry = build_default_tool_registry(memory_repo, rag, guardian)
            executor = DomainStepExecutor(repo=memory_repo, tool_registry=registry)
            first_orchestrator = TrustPayOrchestrator(
                llm_bundle=bundle,
                tool_registry=registry,
                step_executor=executor,
                checkpointer=first_saver,
            )

            interrupted = await first_orchestrator.run(
                ctx,
                run_id=f"run-{suffix}",
                thread_id=thread_id,
                message="Mua giúp tôi cái đó ngay đi.",
            )
            assert interrupted.get("__interrupt__")
            assert await first_saver.aget_tuple(
                {"configurable": {"thread_id": thread_id, "tenant_id": tenant_id, "user_id": user_id}}
            ) is not None
            assert await first_saver.aget_tuple(
                {"configurable": {"thread_id": thread_id, "tenant_id": tenant_id, "user_id": wrong_owner.user_id}}
            ) is None

            await first_repo.close()
            first_repo = None
            second_repo = PostgresRepository(runtime_dsn)
            await second_repo.open()
            second_saver = PostgresCheckpointSaver(second_repo)
            second_orchestrator = TrustPayOrchestrator(
                llm_bundle=bundle,
                tool_registry=registry,
                step_executor=executor,
                checkpointer=second_saver,
            )
            resumed = await second_orchestrator.resume(
                ctx,
                run_id=f"run-{suffix}",
                thread_id=thread_id,
                answers={"product": "bàn phím cơ KB-MECH-01 dưới 1,5 triệu"},
            )
            assert not resumed.get("__interrupt__")
            assert resumed["clarification_needed"] is False
            assert resumed["final_answer"]

            manager_before_restart = RunManager(
                second_repo, orchestrator=second_orchestrator
            )

            async def _execute(ctx, record, emit):
                return await second_orchestrator.run(
                    ctx,
                    run_id=record.run_id,
                    thread_id=record.thread_id,
                    message="Xin chào",
                    emit_event=emit,
                )

            completed_run = await manager_before_restart.start_run(
                ctx,
                message="Xin chào",
                thread_id=f"resync-{suffix}",
                executor=_execute,
            )
            assert completed_run.task is not None
            await completed_run.task
            assert completed_run.status == "completed"
            assert completed_run.last_event_cursor > 0

            await second_repo.close()
            second_repo = None
            third_repo = configured_app.state.repo
            await third_repo.open()
            manager_after_restart = configured_app.state.run_manager
            resync_response = await stream_chat_run_events(
                run_id=completed_run.run_id,
                cursor=completed_run.last_event_cursor,
                last_event_id=None,
                ctx=ctx,
                run_manager=manager_after_restart,
            )
            assert resync_response.headers["X-TrustPay-Resync-Required"] == "true"
            assert [chunk async for chunk in resync_response.body_iterator] == [
                ": resync_required\n\n"
            ]
            canonical = await get_chat_run(
                completed_run.run_id, ctx, manager_after_restart
            )
            assert canonical["status"] == "completed"
            assert canonical["final_answer_vi"]
            with pytest.raises(ForbiddenError):
                await get_chat_run(
                    completed_run.run_id, wrong_owner, manager_after_restart
                )
        finally:
            if first_repo is not None:
                await first_repo.close()
            if second_repo is not None:
                await second_repo.close()
            if third_repo is not None:
                await third_repo.close()
            admin.execute(
                "DO $$ BEGIN IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'trustpay_runtime') "
                "THEN EXECUTE 'ALTER ROLE trustpay_runtime PASSWORD NULL'; END IF; END $$"
            )
            admin.execute("DELETE FROM public.checkpoints WHERE tenant_id = %s", (tenant_id,))
            admin.execute("DELETE FROM public.memberships WHERE tenant_id = %s", (tenant_id,))
            admin.execute("DELETE FROM public.tenants WHERE id = %s", (tenant_id,))
            admin.execute("DELETE FROM public.profiles WHERE id = %s", (user_id,))


@pytest.mark.asyncio
async def test_sse_reconnect_process_restart_or_canonical_resync(
    tenant_a_ctx: RequestContext, tenant_b_ctx: RequestContext
) -> None:
    repo = MemoryRepository(seed=True)
    run = await repo.create_run(
        tenant_a_ctx.tenant_id,
        tenant_a_ctx.user_id,
        session_id=tenant_a_ctx.session_id,
        thread_id="thread-resync",
        request_id="request-resync",
        intents=[],
    )
    await repo.update_run(
        tenant_a_ctx.tenant_id,
        tenant_a_ctx.user_id,
        run.id,
        status="completed",
        last_event_seq=4,
    )

    class CheckpointGraph:
        async def aget_state(self, config):
            assert config["configurable"]["tenant_id"] == tenant_a_ctx.tenant_id
            assert config["configurable"]["user_id"] == tenant_a_ctx.user_id
            return SimpleNamespace(
                values={
                    "final_answer": "Canonical restored answer",
                    "agent_results_by_step": {},
                    "evidence_by_id": {},
                    "proposals_by_id": {},
                    "degraded": False,
                }
            )

    manager = RunManager(repo, orchestrator=SimpleNamespace(graph=CheckpointGraph()))
    response = await stream_chat_run_events(
        run_id=run.id,
        cursor=2,
        last_event_id=None,
        ctx=tenant_a_ctx,
        run_manager=manager,
    )
    assert response.headers["X-TrustPay-Resync-Required"] == "true"
    frames = [chunk async for chunk in response.body_iterator]
    assert frames == [": resync_required\n\n"]
    assert manager._runs[run.id].last_event_cursor == 4

    canonical = await get_chat_run(run.id, tenant_a_ctx, manager)
    assert canonical["status"] == "completed"
    assert canonical["final_answer_vi"] == "Canonical restored answer"

    with pytest.raises(ForbiddenError):
        await get_chat_run(run.id, tenant_b_ctx, manager)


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
