"""Vietnamese input normalizer and bounded DAG intent router (A05 / T03)."""

from __future__ import annotations

import re
import unicodedata
from collections import deque
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.core.contracts import RequestContext
from app.core.money import parse_vnd_text
from app.llm.base import DecisionRouteResult, DecisionRouterAdapter

DomainIntent = Literal["shopping", "finance", "personal", "sales", "payment", "rag_faq"]
VALID_DOMAIN_INTENTS: frozenset[str] = frozenset(
    {"shopping", "finance", "personal", "sales", "payment", "rag_faq"}
)

MAX_DAG_TASKS = 5
MAX_DAG_DEPTH = 2

_NEGATION_RE = re.compile(
    r"\b(không(?:\s+quá|\s+phải|\s+muốn|\s+cần|\s+được)?|chưa|đừng|tránh|khỏi|miễn|ngoại trừ)\b",
    re.IGNORECASE,
)
_SKU_RE = re.compile(r"\b([A-Z]{2,}[A-Z0-9]*(?:-[A-Z0-9]+)+)\b")
_WHITESPACE_RE = re.compile(r"\s+")

_READ_AGENTS = {"shopping", "sales", "finance", "rag_faq"}
_PROPOSE_AGENTS = {"payment", "personal"}


def _fold_vi(text: str) -> str:
    nfd = unicodedata.normalize("NFD", text)
    return (
        "".join(ch for ch in nfd if unicodedata.category(ch) != "Mn")
        .replace("đ", "d")
        .replace("Đ", "D")
        .lower()
    )


class NormalizedInput(BaseModel):
    normalized_text: str
    parsed_budget_vnd: int | None = Field(default=None, ge=0)
    has_negation: bool = False
    negations: list[str] = Field(default_factory=list)
    detected_skus: list[str] = Field(default_factory=list)


class PlanStep(BaseModel):
    step_id: str
    agent_id: DomainIntent
    action_mode: Literal["read", "propose"]
    layer: int = Field(ge=0, le=1)
    depends_on: list[str] = Field(default_factory=list)
    goal: str


class ValidatedPlan(BaseModel):
    intents: list[dict[str, Any]] = Field(default_factory=list)
    steps: list[PlanStep] = Field(default_factory=list)
    clarification_needed: bool = False
    clarification_prompt: str | None = None
    missing_slots: list[str] = Field(default_factory=list)
    degraded: bool = False
    degraded_reason: str | None = None
    router_model_id: str = "deterministic"


def normalize_vn_input(text: str) -> NormalizedInput:
    """NFC-normalize Vietnamese input, extract integer VND cap, and preserve negations."""
    nfc = unicodedata.normalize("NFC", text or "")
    normalized = _WHITESPACE_RE.sub(" ", nfc).strip()
    negations = [m.group(0).lower() for m in _NEGATION_RE.finditer(normalized)]
    skus = list(dict.fromkeys(_SKU_RE.findall(normalized)))
    budget_vnd = parse_vnd_text(normalized)
    return NormalizedInput(
        normalized_text=normalized,
        parsed_budget_vnd=budget_vnd,
        has_negation=bool(negations),
        negations=negations,
        detected_skus=skus,
    )


def validate_dag_invariants(
    steps: list[PlanStep],
    *,
    max_tasks: int = MAX_DAG_TASKS,
    max_depth: int = MAX_DAG_DEPTH,
) -> None:
    """Verify DAG is acyclic, bounded by max_tasks <= 5 and depth <= 2."""
    if len(steps) > max_tasks:
        raise ValueError(f"DAG exceeds max_tasks={max_tasks}: got {len(steps)}")

    by_id = {s.step_id: s for s in steps}
    if len(by_id) != len(steps):
        raise ValueError("DAG contains duplicate step_id")

    indegree: dict[str, int] = {s.step_id: 0 for s in steps}
    dependents: dict[str, list[str]] = {s.step_id: [] for s in steps}
    for step in steps:
        for dep in step.depends_on:
            if dep not in by_id:
                raise ValueError(f"Step '{step.step_id}' depends on unknown step '{dep}'")
            indegree[step.step_id] += 1
            dependents[dep].append(step.step_id)

    queue: deque[tuple[str, int]] = deque(
        (sid, 1) for sid, deg in indegree.items() if deg == 0
    )
    visited = 0
    observed_depth = 0
    while queue:
        sid, depth = queue.popleft()
        visited += 1
        observed_depth = max(observed_depth, depth)
        if depth > max_depth:
            raise ValueError(f"DAG depth {depth} exceeds max_depth={max_depth}")
        for nxt in dependents[sid]:
            indegree[nxt] -= 1
            if indegree[nxt] == 0:
                queue.append((nxt, depth + 1))

    if visited != len(steps):
        raise ValueError("DAG contains a cycle")


def _extract_intents_from_signals(
    normalized_text: str,
    decision: DecisionRouteResult,
    preferred_agents: list[str] | None,
) -> list[DomainIntent]:
    folded = _fold_vi(normalized_text)
    selected: list[DomainIntent] = []

    def _add(agent: DomainIntent) -> None:
        if agent not in selected:
            selected.append(agent)

    # Map DecisionRouterAdapter output first
    intent_map: dict[str, DomainIntent] = {
        "shopping": "shopping",
        "personal_task": "personal",
        "sales_quote": "sales",
        "finance_summary": "finance",
        "payment_checkout": "payment",
        "knowledge_qa": "rag_faq",
    }
    if decision.intent in intent_map:
        _add(intent_map[decision.intent])

    for target in decision.target_agents:
        if target in VALID_DOMAIN_INTENTS:
            _add(target)  # type: ignore[arg-type]

    # Deterministic Vietnamese keyword reinforcement so multi-intent queries stay accurate
    is_reminder_only = any(
        kw in folded
        for kw in ("nhac viec", "nhac nho", "len lich nhac", "tao nhac", "ghi nho")
    ) and not any(
        kw in folded
        for kw in ("de xuat thanh toan", "payment proposal", "checkout", "guardian", "duyet chi")
    )

    if any(
        kw in folded
        for kw in (
            "ban phim",
            "chuot",
            "tai nghe",
            "man hinh",
            "laptop",
            "dien thoai",
            "iphone",
            "macbook",
            "ipad",
            "loa",
            "dong ho",
            "camera",
            "san pham",
            "mua",
            "tim mua",
            "goi y",
            "catalog",
            "phu kien",
            "gio hang",
            "dat hang",
            "link mua",
            "tim tren web",
            "tim tren google",
            "google shopping",
            "so sanh gia",
        )
    ):
        _add("shopping")
    if any(
        kw in folded
        for kw in (
            "bao gia",
            "ton kho",
            "kiem tra kho",
            "nha ban",
            "merchant",
            "a2a",
            "don nhap",
            "tao don",
            "khach hang",
            "cho khach",
            "tra loi khach",
            "phan hoi khach",
            "soan phan hoi",
            "tin nhan tra loi",
        )
    ):
        _add("sales")
    if any(
        kw in folded
        for kw in ("ngan sach", "chi tieu", "han muc", "so du", "con lai", "budget", "vi", "kha dung")
    ):
        _add("finance")
    if not is_reminder_only and any(
        kw in folded
        for kw in (
            "thanh toan",
            "checkout",
            "duyet chi",
            "de xuat thanh toan",
            "tra tien",
            "proposal",
            "guardian",
            "payment",
            "doi soat",
            "chuyen khoan",
            "ck",
            "chuyen tien",
            "gui tien",
            "banh tien",
            "transfer",
        )
    ):
        _add("payment")
    elif not is_reminder_only and any(
        kw in folded
        for kw in ("mua giup", "dat mua giup", "neu phu hop")
    ) and (
        any(
            kw in folded
            for kw in (
                "ban phim",
                "chuot",
                "tai nghe",
                "man hinh",
                "laptop",
                "san pham",
                "keyboard",
                "mouse",
                "phu kien",
                "thiet bi",
                "hang",
            )
        )
        or parse_vnd_text(normalized_text) is not None
        or bool(_SKU_RE.findall(normalized_text))
    ):
        _add("payment")
    if any(kw in folded for kw in ("nhac", "viec", "task", "lich", "todo", "reminder", "ghi nho")):
        _add("personal")
    if any(
        kw in folded
        for kw in (
            "chinh sach",
            "bao hanh",
            "doi tra",
            "an toan",
            "vietqr",
            "quy dinh",
            "huong dan",
            "faq",
            "tra cuu web cong khai",
            "tim tren web cong khai",
            "la gi",
            "tai sao",
        )
    ):
        _add("rag_faq")

    if is_reminder_only and "payment" in selected:
        selected = [a for a in selected if a != "payment"]

    for pref in preferred_agents or []:
        if pref in VALID_DOMAIN_INTENTS:
            _add(pref)  # type: ignore[arg-type]

    return selected


_VAGUE_DEMONSTRATIVE_RE = re.compile(
    r"\b(?:cai\s+(?:do|nay|kia)|mon\s+(?:do|nay|kia)|thu\s+(?:do|nay|kia)|chot\s+giup)\b"
)


def _detect_missing_slots(
    normalized_text: str,
    intents: list[DomainIntent],
    decision: DecisionRouteResult,
    *,
    parsed_budget_vnd: int | None,
    detected_skus: list[str],
    media_refs: list[str],
    clarification_answer: dict[str, Any] | str | None,
) -> tuple[bool, str | None, list[str]]:
    """Detect missing critical slots (T03) unless user already answered clarification."""
    if clarification_answer:
        return False, None, []

    folded = _fold_vi(normalized_text)
    words = [w for w in re.findall(r"[\w]+", folded) if w]

    # Greetings (chào, xin chào, hello, hi...) should not be blocked by clarification interrupt
    greetings = {
        "chao",
        "xin chao",
        "chao ban",
        "choa",
        "choa ban",
        "hello",
        "hi",
        "hey",
        "halo",
        "alo",
        "chao shop",
        "chao em",
        "chao anh",
        "chao chi",
        "chao bot",
        "chao tro ly",
    }
    if folded in greetings or any(folded.startswith(g + " ") for g in greetings):
        return False, None, []

    if decision.requires_clarification and decision.clarification_question_vi:
        return True, decision.clarification_question_vi, ["intent"]

    if not intents or len(words) < 2:
        return (
            True,
            "Bạn muốn TrustPay AI hỗ trợ nội dung nào: tìm mua sản phẩm, kiểm tra ngân sách, hỏi chính sách, tạo nhắc việc hay lập đề xuất thanh toán?",
            ["intent"],
        )

    has_product_noun = any(
        kw in folded
        for kw in (
            "ban phim",
            "chuot",
            "tai nghe",
            "man hinh",
            "laptop",
            "dien thoai",
            "iphone",
            "macbook",
            "ipad",
            "loa",
            "dong ho",
            "camera",
            "sac",
            "san pham",
            "keyboard",
            "mouse",
            "phu kien",
            "thiet bi",
            "hang",
        )
    )

    # Vague demonstrative request without concrete product/SKU/budget/media ("Mua giúp tôi cái đó", "Chốt giúp mình món kia")
    if _VAGUE_DEMONSTRATIVE_RE.search(folded) and not has_product_noun and not detected_skus and not media_refs and parsed_budget_vnd is None:
        return (
            True,
            "Bạn muốn tìm hoặc chốt sản phẩm cụ thể nào và ngân sách dự kiến tối đa là bao nhiêu VND?",
            ["product_query", "budget_vnd"],
        )

    # Ambiguous shopping request without any category/product/budget/media
    if set(intents) <= {"shopping", "sales"} and not media_refs and not detected_skus:
        if not has_product_noun and parsed_budget_vnd is None and len(words) <= 6:
            return (
                True,
                "Bạn muốn tìm sản phẩm nào và ngân sách dự kiến tối đa là bao nhiêu VND?",
                ["product_query", "budget_vnd"],
            )

    # Payment intent with zero product/SKU/order/proposal/guardian reference and vague command ("Thanh toán đi.")
    if "payment" in intents and "shopping" not in intents and "sales" not in intents:
        has_ref = bool(detected_skus) or bool(media_refs) or any(
            kw in folded
            for kw in (
                "ord-",
                "quote-",
                "prop-",
                "don hang",
                "gio hang",
                "ban phim",
                "chuot",
                "guardian",
                "payment",
                "de xuat",
                "doi soat",
                "trang thai",
                "chuyen khoan",
                "ck",
                "chuyen tien",
                "shop",
                "tenant",
                "techvn",
            )
        )
        if not has_ref and parsed_budget_vnd is None and len(words) <= 6:
            return (
                True,
                "Bạn muốn lập đề xuất thanh toán cho đơn hàng, mã báo giá (quote) hoặc sản phẩm nào?",
                ["order_or_sku_ref"],
            )

    # Reminder / personal task with completely vague prompt ("nhắc tôi" / "tạo nhắc việc")
    if intents == ["personal"] and len(words) <= 4 and not any(
        kw in folded for kw in ("mai", "hom nay", "tuan", "gio", "h", "thanh toan", "don", "hop", "xem")
    ):
        return (
            True,
            "Bạn muốn nhắc việc về nội dung gì và vào thời gian nào (theo giờ Việt Nam)?",
            ["task_title", "due_at"],
        )

    return False, None, []


async def build_validated_dag(
    ctx: RequestContext,
    normalized_text: str,
    decision_adapter: DecisionRouterAdapter,
    *,
    media_refs: list[str] | None = None,
    preferred_agents: list[str] | None = None,
    parsed_budget_vnd: int | None = None,
    detected_skus: list[str] | None = None,
    clarification_answer: dict[str, Any] | str | None = None,
) -> ValidatedPlan:
    """Route normalized input via DecisionRouterAdapter and enforce bounded acyclic DAG (<=5 tasks, depth <=2)."""
    degraded = False
    degraded_reason: str | None = None
    try:
        decision = await decision_adapter.route_intent(
            normalized_text,
            context_summary=f"tenant={ctx.tenant_id}; role={ctx.role}; media_count={len(media_refs or [])}",
            locale=ctx.locale,
        )
        if decision.provider_mode == "degraded":
            degraded = True
            degraded_reason = decision.degraded_reason
    except Exception as exc:
        degraded = True
        degraded_reason = f"router_error:{type(exc).__name__}"
        decision = DecisionRouteResult(
            intent="knowledge_qa",
            target_agents=["shopping"],
            requires_clarification=False,
            budget_vnd=parsed_budget_vnd,
            confidence=0.5,
            model_id="fallback-deterministic",
            provider_mode="degraded",
            degraded_reason=degraded_reason,
        )

    intents = _extract_intents_from_signals(normalized_text, decision, preferred_agents)

    # If payment is requested alongside shopping, include finance check automatically for safety
    if "payment" in intents and "finance" not in intents:
        intents.append("finance")

    clarify_needed, clarify_prompt, missing_slots = _detect_missing_slots(
        normalized_text,
        intents,
        decision,
        parsed_budget_vnd=parsed_budget_vnd if parsed_budget_vnd is not None else decision.budget_vnd,
        detected_skus=detected_skus or [],
        media_refs=media_refs or [],
        clarification_answer=clarification_answer,
    )

    if clarify_needed:
        return ValidatedPlan(
            intents=[{"intent": i} for i in intents],
            steps=[],
            clarification_needed=True,
            clarification_prompt=clarify_prompt,
            missing_slots=missing_slots,
            degraded=degraded,
            degraded_reason=degraded_reason,
            router_model_id=decision.model_id,
        )

    # Reserve slots for business steps before adding ancillary FAQ retrieval.
    priority_order: list[DomainIntent] = ["shopping", "sales", "finance", "payment", "personal", "rag_faq"]
    selected = [a for a in priority_order if a in intents][:MAX_DAG_TASKS]
    ordered_intents = [a for a in selected if a in _READ_AGENTS] + [
        a for a in selected if a in _PROPOSE_AGENTS
    ]
    if not ordered_intents:
        ordered_intents = ["rag_faq"]

    read_steps: list[PlanStep] = []
    propose_steps: list[PlanStep] = []

    for idx, agent_id in enumerate(ordered_intents, start=1):
        if agent_id in _READ_AGENTS:
            read_steps.append(
                PlanStep(
                    step_id=f"step_{idx}_{agent_id}",
                    agent_id=agent_id,
                    action_mode="read",
                    layer=0,
                    depends_on=[],
                    goal=f"Execute {agent_id} read/retrieval for user query",
                )
            )
        else:
            propose_steps.append(
                PlanStep(
                    step_id=f"step_{idx}_{agent_id}",
                    agent_id=agent_id,
                    action_mode="propose",
                    layer=1 if read_steps else 0,
                    depends_on=[rs.step_id for rs in read_steps],
                    goal=f"Execute {agent_id} proposal draft grounded on retrieved evidence",
                )
            )

    steps = [*read_steps, *propose_steps][:MAX_DAG_TASKS]
    validate_dag_invariants(steps, max_tasks=MAX_DAG_TASKS, max_depth=MAX_DAG_DEPTH)

    return ValidatedPlan(
        intents=[{"intent": s.agent_id, "step_id": s.step_id, "layer": s.layer} for s in steps],
        steps=steps,
        clarification_needed=False,
        clarification_prompt=None,
        missing_slots=[],
        degraded=degraded,
        degraded_reason=degraded_reason,
        router_model_id=decision.model_id,
    )
