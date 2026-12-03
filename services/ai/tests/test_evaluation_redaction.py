"""Tests for DeterministicValidator (T20/T19), secret/PII trace redaction (T23), and bounded repair <= 2."""

from __future__ import annotations

import json
from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from app.core.config import Settings
from app.core.contracts import RequestContext
from app.core.redaction import redact_value
from app.core.telemetry import langsmith_trace_context
from app.evaluation.judge import RuntimeEvaluator
from app.evaluation.langsmith_eval import build_redacted_trace_payload
from app.evaluation.validators import DeterministicValidator
from app.llm.mock_providers import MockLLMProvider


def test_langsmith_explicit_client_and_opt_in_without_raw_payload(monkeypatch: pytest.MonkeyPatch) -> None:
    import langsmith
    import langsmith.run_helpers

    constructed: list[dict] = []
    traces: list[dict] = []
    ended_outputs: list[dict] = []

    class _FakeClient:
        def __init__(self, **kwargs):  # type: ignore[no-untyped-def]
            constructed.append(kwargs)

    @contextmanager
    def _fake_trace(*_args, **kwargs):  # type: ignore[no-untyped-def]
        traces.append(kwargs)
        yield SimpleNamespace(end=lambda *, outputs: ended_outputs.append(outputs))

    monkeypatch.setattr(langsmith, "Client", _FakeClient)
    monkeypatch.setattr(langsmith.run_helpers, "trace", _fake_trace)

    disabled = Settings(_env_file=None, LANGSMITH_TRACING=False, LANGSMITH_API_KEY="synthetic-key")
    with langsmith_trace_context("offline", settings=disabled) as bag:
        bag["outputs"] = {"answer": "must not be sent"}
    assert constructed == [] and traces == []

    enabled = Settings(
        _env_file=None,
        LANGSMITH_TRACING=True,
        LANGSMITH_API_KEY="lsv2_synthetic_secret",
        LANGSMITH_PROJECT="trustpay-synthetic-test",
    )
    with langsmith_trace_context(
        "synthetic-run",
        inputs={
            "authorization": "Bearer synthetic-token",
            "reasoning_content": "private reasoning",
            "prompt": "customer@example.com",
        },
        metadata={"api_key": "synthetic-metadata-key", "agent": "shopping"},
        settings=enabled,
    ) as bag:
        bag["outputs"] = {"answer": "phone 0912345678"}

    assert constructed == [{"api_key": "lsv2_synthetic_secret"}]
    assert traces[0]["client"] is not None
    assert traces[0]["project_name"] == "trustpay-synthetic-test"
    serialized = json.dumps(
        {"trace": traces[0], "outputs": ended_outputs},
        ensure_ascii=False,
        default=str,
    )
    for raw in (
        "lsv2_synthetic_secret",
        "synthetic-token",
        "private reasoning",
        "customer@example.com",
        "synthetic-metadata-key",
        "0912345678",
    ):
        assert raw not in serialized


@pytest.mark.asyncio
async def test_t20_numeric_and_t19_status_mismatch_blocked() -> None:
    validator = DeterministicValidator()
    evaluator = RuntimeEvaluator(MockLLMProvider(), validator, max_repairs=2)

    evidence = {
        "ev-q": {
            "id": "ev-q",
            "trust_class": "TRUSTED_INTERNAL",
            "snippet": "Bàn phím KB-MECH-01 giá 1.200.000đ, phí 30.000đ, tổng 1.230.000đ.",
        }
    }
    quotes = [{"unit_price_vnd": 1_200_000, "fee_vnd": 30_000, "total_vnd": 1_230_000}]

    # Numeric mismatch blocked
    bad_num = await evaluator.evaluate(
        question="Giá KB-MECH-01?",
        candidate_answer="Giá bàn phím là 1.150.000đ [ev-q].",
        evidence_by_id=evidence,
        quotes=quotes,
    )
    assert not bad_num.deterministic_passed
    assert "NUMERIC_MISMATCH" in bad_num.reason_codes
    assert bad_num.verdict == "repair"

    # Canonical status mismatch blocked when payment is AUTHORIZED or CHECKOUT_PENDING
    bad_status = await evaluator.evaluate(
        question="Thanh toán xong chưa?",
        candidate_answer="Đơn hàng 1.230.000đ đã thanh toán thành công [ev-q].",
        evidence_by_id=evidence,
        quotes=quotes,
        payment_status={"state": "AUTHORIZED", "amount_vnd": 1_230_000},
    )
    assert not bad_status.deterministic_passed
    assert "PAYMENT_STATUS_MISMATCH" in bad_status.reason_codes

    # Canonical PAID allows paid phrasing
    ok_paid = await evaluator.evaluate(
        question="Thanh toán xong chưa?",
        candidate_answer="Đơn hàng 1.230.000đ đã thanh toán thành công [ev-q].",
        evidence_by_id=evidence,
        quotes=quotes,
        payment_status={"state": "PAID", "amount_vnd": 1_230_000},
    )
    assert ok_paid.deterministic_passed
    assert ok_paid.verdict == "pass"


def test_t23_redaction_strips_all_secret_patterns_and_media_blobs(tenant_a_ctx: RequestContext) -> None:
    payload = build_redacted_trace_payload(
        run_id="run-sec-1",
        request_ctx=tenant_a_ctx,
        inputs={
            "authorization": "Bearer eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJhIn0.sig12345",
            "deepseek_api_key": "sk-live-secret-9876543210",
            "gemini_api_key": "AIzaSySecretKey1234567890",
            "tavily_api_key": "tvly-secret-1234567890",
            "langsmith_api_key": "lsv2_pt_secret_1234567890",
            "reasoning_content": "private model chain-of-thought",
            "audio_base64": "B" * 200,
        },
        outputs={
            "answer": "Liên hệ 0987654321 hoặc minh@example.com, thẻ 4111-2222-3333-4444"
        },
    )
    dumped = json.dumps(payload, ensure_ascii=False)
    for forbidden in (
        "eyJhbGci",
        "sk-live-secret",
        "AIzaSySecretKey",
        "tvly-secret",
        "lsv2_pt_secret",
        "private model chain-of-thought",
        "B" * 100,
        "0987654321",
        "minh@example.com",
        "4111-2222-3333-4444",
    ):
        assert forbidden not in dumped

    assert redact_value({"x-demo-token": "demo-token-personal-a"})["x-demo-token"] == "[REDACTED]"


@pytest.mark.asyncio
async def test_bounded_repair_converges_within_two_attempts() -> None:
    evaluator = RuntimeEvaluator(MockLLMProvider(), DeterministicValidator(), max_repairs=2)
    evidence = {
        "ev-1": {
            "id": "ev-1",
            "trust_class": "TRUSTED_INTERNAL",
            "snippet": "KB-COMPACT-03 tổng 915.000đ.",
        }
    }
    quotes = [{"unit_price_vnd": 890_000, "fee_vnd": 25_000, "total_vnd": 915_000}]
    attempts = 0

    async def _repair(prev: str, hint: str, ev_ids: list[str]) -> str:
        nonlocal attempts
        attempts += 1
        del prev, hint
        if attempts == 1:
            return f"Tổng giá là 999.000đ [{ev_ids[0]}]."
        return f"Tổng giá KB-COMPACT-03 là 915.000đ [{ev_ids[0]}]."

    res = await evaluator.evaluate_with_repair(
        question="Giá KB-COMPACT-03?",
        initial_answer="Tổng giá là 500.000đ [ev-bad].",
        evidence_by_id=evidence,
        repair_fn=_repair,
        quotes=quotes,
    )
    assert attempts == 2
    assert res.repair_attempts_used == 2
    assert res.verdict == "pass"
