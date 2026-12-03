"""RuntimeEvaluator combining DeterministicValidator + Gemini/Mock JudgeAdapter with bounded repair (A08)."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.core.contracts import AgentFact, EvidenceRef, PaymentStatus, QuoteSnapshot
from app.evaluation.validators import (
    DeterministicValidationResult,
    DeterministicValidator,
    DeterministicViolation,
    _get_field,
)
from app.llm.base import JudgeAdapter, ProviderMode
from app.storage.base import FinanceSummaryRecord

RepairCallback = Callable[[str, str, list[str]], Awaitable[str]]


class EvaluationChecks(BaseModel):
    """Six-dimension evaluation scorecard."""

    relevance: float = Field(ge=0.0, le=1.0)
    groundedness: float = Field(ge=0.0, le=1.0)
    completeness: float = Field(ge=0.0, le=1.0)
    citation_support: float = Field(ge=0.0, le=1.0)
    language: float = Field(ge=0.0, le=1.0)
    consistency: float = Field(ge=0.0, le=1.0)


class EvaluationResult(BaseModel):
    """Canonical evaluation verdict emitted by RuntimeEvaluator."""

    verdict: Literal["pass", "repair", "abstain", "review"]
    checks: EvaluationChecks
    unsupported_claims: list[str] = Field(default_factory=list)
    reason_codes: list[str] = Field(default_factory=list)
    repair_hint: str | None = None
    deterministic_passed: bool
    deterministic_violations: list[DeterministicViolation] = Field(default_factory=list)
    repair_attempts_used: int = Field(default=0, ge=0)
    max_repairs: int = Field(default=2, ge=0)
    provider_mode: ProviderMode = "mock"
    model_id: str = "deterministic-validator"
    final_answer: str | None = None


def _evidence_snippets_from_map(
    evidence_by_id: dict[str, EvidenceRef | dict[str, Any]],
) -> list[str]:
    snippets: list[str] = []
    for ev_id, ev in evidence_by_id.items():
        title = str(_get_field(ev, "title") or "")
        span = str(_get_field(ev, "span") or "")
        snippet = str(_get_field(ev, "snippet") or "")
        source_uri = str(_get_field(ev, "source_uri") or "")
        trust_class = str(_get_field(ev, "trust_class") or "TRUSTED_INTERNAL")
        parts = [f"[{ev_id}] ({trust_class})"]
        if title:
            parts.append(title)
        if source_uri.startswith(("http://", "https://")):
            parts.append(f"URL: {source_uri}")
        if span:
            parts.append(span)
        if snippet:
            parts.append(snippet)
        snippets.append(" — ".join(parts))
    return snippets


def _detect_vietnamese_score(text: str) -> float:
    if not text or not text.strip():
        return 0.0
    # Reward presence of Vietnamese diacritics or standard financial terms
    has_vi = any("\u00c0" <= ch <= "\u1ef9" for ch in text)
    return 0.95 if has_vi else 0.75


class RuntimeEvaluator:
    """Runs DeterministicValidator BEFORE JudgeAdapter with bounded repair budget (max_repairs=2)."""

    def __init__(
        self,
        judge_adapter: JudgeAdapter,
        deterministic_validator: DeterministicValidator | None = None,
        *,
        max_repairs: int = 2,
    ) -> None:
        self._judge = judge_adapter
        self._validator = deterministic_validator or DeterministicValidator()
        self.max_repairs = max(0, max_repairs)

    async def evaluate(
        self,
        *,
        question: str,
        candidate_answer: str,
        evidence_by_id: dict[str, EvidenceRef | dict[str, Any]],
        facts: list[AgentFact | dict[str, Any]] | None = None,
        quotes: list[QuoteSnapshot | dict[str, Any]] | None = None,
        finance_summary: FinanceSummaryRecord | dict[str, Any] | None = None,
        payment_status: PaymentStatus | dict[str, Any] | None = None,
        tenant_id: str | None = None,
        user_stated_vnd: list[int] | None = None,
        require_citations_when_numbers_present: bool = False,
        repair_attempts_used: int = 0,
    ) -> EvaluationResult:
        """Evaluate a candidate answer deterministically first, then via JudgeAdapter."""
        det: DeterministicValidationResult = self._validator.validate(
            candidate_answer=candidate_answer,
            evidence_by_id=evidence_by_id,
            facts=facts,
            quotes=quotes,
            finance_summary=finance_summary,
            payment_status=payment_status,
            tenant_id=tenant_id,
            user_stated_vnd=user_stated_vnd,
            require_citations_when_numbers_present=require_citations_when_numbers_present,
        )

        lang_score = _detect_vietnamese_score(candidate_answer)
        citation_score = 1.0 if not det.missing_evidence_ids else 0.0
        consistency_score = 1.0 if det.passed else 0.1

        # 1. Deterministic gate blocks invalid/unsafe output BEFORE calling LLM judge
        if not det.passed:
            codes = det.reason_codes
            if "SECRET_OR_PII_LEAK" in codes or "PROMPT_INJECTION_ESCALATION" in codes:
                verdict: Literal["pass", "repair", "abstain", "review"] = (
                    "abstain" if repair_attempts_used >= self.max_repairs else "repair"
                )
            elif "PAYMENT_STATUS_MISMATCH" in codes and repair_attempts_used >= self.max_repairs:
                verdict = "abstain"
            elif repair_attempts_used >= self.max_repairs or (
                not evidence_by_id and "NUMERIC_MISMATCH" in codes
            ):
                verdict = "abstain"
            else:
                verdict = "repair"

            unsupported = [
                f"{v.code}: {v.detail or v.message_vi}" for v in det.violations
            ]
            return EvaluationResult(
                verdict=verdict,
                checks=EvaluationChecks(
                    relevance=0.5,
                    groundedness=0.0,
                    completeness=0.4,
                    citation_support=citation_score,
                    language=lang_score,
                    consistency=consistency_score,
                ),
                unsupported_claims=unsupported,
                reason_codes=codes,
                repair_hint=det.repair_hint,
                deterministic_passed=False,
                deterministic_violations=det.violations,
                repair_attempts_used=repair_attempts_used,
                max_repairs=self.max_repairs,
                provider_mode="mock",
                model_id="deterministic-validator",
                final_answer=candidate_answer,
            )

        # 2. If no evidence and answer is non-trivial when numbers exist, abstain cleanly
        snippets = _evidence_snippets_from_map(evidence_by_id)
        for fact in facts or []:
            k = _get_field(fact, "key", "")
            v = _get_field(fact, "value", "")
            u = _get_field(fact, "unit", "")
            snippets.append(f"[fact:{k}] {k}={v} {u}".strip())

        judge_verdict = await self._judge.evaluate_grounding(
            question=question,
            draft_answer=candidate_answer,
            evidence_snippets=snippets,
        )

        # Combine judge verdict with bounded repair budget
        mapped_verdict: Literal["pass", "repair", "abstain", "review"]
        reason_codes: list[str] = []
        repair_hint: str | None = None

        if judge_verdict.suggested_action == "pass" and judge_verdict.grounded:
            mapped_verdict = "pass"
            reason_codes = ["GROUNDED_PASS"]
        elif judge_verdict.suggested_action == "abstain":
            mapped_verdict = "abstain"
            reason_codes = ["INSUFFICIENT_EVIDENCE"]
            repair_hint = judge_verdict.reason_vi
        else:
            if repair_attempts_used >= self.max_repairs:
                mapped_verdict = "abstain"
                reason_codes = ["REPAIR_BUDGET_EXHAUSTED"]
            else:
                mapped_verdict = "repair"
                reason_codes = ["JUDGE_UNSUPPORTED_CLAIMS"]
            repair_hint = judge_verdict.reason_vi

        if det.injection_in_evidence:
            reason_codes.append("UNTRUSTED_INJECTION_IGNORED")

        groundedness_score = float(judge_verdict.score)
        completeness_score = 0.9 if mapped_verdict == "pass" else 0.6
        relevance_score = 0.9 if mapped_verdict == "pass" else 0.7

        return EvaluationResult(
            verdict=mapped_verdict,
            checks=EvaluationChecks(
                relevance=relevance_score,
                groundedness=groundedness_score,
                completeness=completeness_score,
                citation_support=citation_score,
                language=lang_score,
                consistency=consistency_score,
            ),
            unsupported_claims=list(judge_verdict.unsupported_claims),
            reason_codes=reason_codes,
            repair_hint=repair_hint,
            deterministic_passed=True,
            deterministic_violations=det.violations,
            repair_attempts_used=repair_attempts_used,
            max_repairs=self.max_repairs,
            provider_mode=judge_verdict.provider_mode,
            model_id=judge_verdict.model_id,
            final_answer=candidate_answer,
        )

    async def evaluate_with_repair(
        self,
        *,
        question: str,
        initial_answer: str,
        evidence_by_id: dict[str, EvidenceRef | dict[str, Any]],
        repair_fn: RepairCallback,
        facts: list[AgentFact | dict[str, Any]] | None = None,
        quotes: list[QuoteSnapshot | dict[str, Any]] | None = None,
        finance_summary: FinanceSummaryRecord | dict[str, Any] | None = None,
        payment_status: PaymentStatus | dict[str, Any] | None = None,
        tenant_id: str | None = None,
        user_stated_vnd: list[int] | None = None,
        require_citations_when_numbers_present: bool = False,
    ) -> EvaluationResult:
        """Run evaluation with bounded repair loop (<= max_repairs) over original evidence only."""
        current_answer = initial_answer
        trusted_evidence_ids = [
            ev_id
            for ev_id, ev in evidence_by_id.items()
            if str(_get_field(ev, "trust_class", "TRUSTED_INTERNAL")) == "TRUSTED_INTERNAL"
        ] or list(evidence_by_id.keys())

        result = await self.evaluate(
            question=question,
            candidate_answer=current_answer,
            evidence_by_id=evidence_by_id,
            facts=facts,
            quotes=quotes,
            finance_summary=finance_summary,
            payment_status=payment_status,
            tenant_id=tenant_id,
            user_stated_vnd=user_stated_vnd,
            require_citations_when_numbers_present=require_citations_when_numbers_present,
            repair_attempts_used=0,
        )

        attempts = 0
        while result.verdict == "repair" and attempts < self.max_repairs:
            attempts += 1
            hint = result.repair_hint or "Sửa câu trả lời chỉ dựa trên bằng chứng xác thực."
            current_answer = await repair_fn(current_answer, hint, trusted_evidence_ids)
            result = await self.evaluate(
                question=question,
                candidate_answer=current_answer,
                evidence_by_id=evidence_by_id,
                facts=facts,
                quotes=quotes,
                finance_summary=finance_summary,
                payment_status=payment_status,
                tenant_id=tenant_id,
                user_stated_vnd=user_stated_vnd,
                require_citations_when_numbers_present=require_citations_when_numbers_present,
                repair_attempts_used=attempts,
            )

        if result.verdict == "repair":
            # Budget exhausted: force safe abstain/review fallback
            fallback_verdict: Literal["abstain", "review"] = (
                "review"
                if "PAYMENT_STATUS_MISMATCH" in result.reason_codes
                else "abstain"
            )
            result = result.model_copy(
                update={
                    "verdict": fallback_verdict,
                    "final_answer": (
                        "Hiện chưa đủ bằng chứng xác thực nhất quán để khẳng định chi tiết này. "
                        "Vui lòng kiểm tra lại báo giá hoặc màn hình Payment Review."
                    ),
                }
            )

        return result
