"""Deterministic offline/CI Vietnamese-aware mock provider implementing all LLM ports (US15)."""

from __future__ import annotations

import hashlib
import json
import math
import re
import unicodedata
from typing import Any

from app.core.money import parse_vnd_text
from app.llm.base import (
    DecisionRouteResult,
    DecisionRouterAdapter,
    EmbeddingAdapter,
    EmbeddingResult,
    JudgeAdapter,
    JudgeVerdict,
    TextGenerationAdapter,
    TextGenerationResult,
)

_NUMBER_RE = re.compile(r"\b\d+(?:[.,]\d+)*\b")


def _fold_vi(text: str) -> str:
    norm = unicodedata.normalize("NFD", text)
    folded = "".join(ch for ch in norm if unicodedata.category(ch) != "Mn")
    return folded.replace("đ", "d").replace("Đ", "D").lower()


def deterministic_hash_embedding(text: str, dim: int = 768) -> list[float]:
    """Produce a deterministic, L2-normalized dense vector of `dim` floats from text."""
    if dim <= 0:
        raise ValueError(f"Embedding dimension must be positive, got {dim}")

    folded = _fold_vi(text or "empty")
    tokens = re.findall(r"[a-z0-9_]+", folded) or ["empty"]
    # Add character 3-grams for Vietnamese morphological overlap
    features: list[str] = list(tokens)
    joined = " ".join(tokens)
    for i in range(max(0, len(joined) - 2)):
        features.append(f"g3:{joined[i:i + 3]}")

    vec = [0.0] * dim
    for feat in features:
        digest = hashlib.sha256(feat.encode("utf-8")).digest()
        # Use 4 projections per feature for smooth distribution across dimensions
        for slot in range(4):
            offset = slot * 8
            bucket = int.from_bytes(digest[offset : offset + 4], "big") % dim
            sign = 1.0 if (digest[offset + 4] & 1) == 0 else -1.0
            weight = 1.0 + (digest[offset + 5] / 255.0) * 0.5
            vec[bucket] += sign * weight

    norm = math.sqrt(sum(v * v for v in vec))
    if norm <= 1e-12:
        vec[0] = 1.0
        return vec
    return [v / norm for v in vec]


class MockLLMProvider(
    TextGenerationAdapter,
    DecisionRouterAdapter,
    EmbeddingAdapter,
    JudgeAdapter,
):
    """100% offline deterministic provider for tests, local dev, and degraded fallback."""

    def __init__(self, *, embedding_dim: int = 768) -> None:
        self.embedding_dim = embedding_dim
        self.model_id = "mock-trustpay-v1"

    @property
    def embedding_revision(self) -> str:
        return "mock:mock-hash-embed-v1"

    async def generate(
        self,
        messages: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]] | None = None,
        json_mode: bool = False,
        max_tokens: int | None = None,
        temperature: float = 0.2,
    ) -> TextGenerationResult:
        del max_tokens, temperature
        last_user = ""
        for msg in reversed(messages):
            if msg.get("role") == "user":
                last_user = str(msg.get("content") or "")
                break

        folded = _fold_vi(last_user)
        budget = parse_vnd_text(last_user)

        if json_mode:
            payload = {
                "mode": "mock",
                "summary_vi": f"Đã xử lý yêu cầu ở chế độ mô phỏng: {last_user[:120]}",
                "detected_budget_vnd": budget,
                "tools_available": [
                    t.get("function", {}).get("name", t.get("name", "tool"))
                    for t in (tools or [])
                ],
            }
            text = json.dumps(payload, ensure_ascii=False)
        elif "ban phim" in folded or "mua" in folded or "san pham" in folded:
            budget_note = (
                f" với ngân sách khoảng {budget:,} VND".replace(",", ".")
                if budget is not None
                else ""
            )
            text = (
                f"[MOCK] Tôi đã tiếp nhận yêu cầu tìm sản phẩm{budget_note}. "
                "Vui lòng xem các báo giá và bằng chứng xác thực từ hệ thống."
            )
        elif "chi tieu" in folded or "ngan sach" in folded or "so du" in folded:
            text = "[MOCK] Tóm tắt ngân sách và lịch sử chi tiêu được lấy trực tiếp từ sổ cái nội bộ."
        elif "nhac viec" in folded or "task" in folded or "cong viec" in folded:
            text = "[MOCK] Đã chuẩn bị bản nháp công việc/nhắc nhở để bạn xác nhận."
        else:
            text = f"[MOCK] Phản hồi ngoại tuyến xác định cho: {last_user[:160]}"

        prompt_tokens = max(1, len(last_user) // 4)
        completion_tokens = max(1, len(text) // 4)
        return TextGenerationResult(
            text=text,
            tool_calls=[],
            model_id=self.model_id,
            provider_mode="mock",
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            finish_reason="stop",
        )

    async def route_intent(
        self,
        user_message: str,
        *,
        context_summary: str = "",
        locale: str = "vi-VN",
    ) -> DecisionRouteResult:
        del context_summary, locale
        folded = _fold_vi(user_message)
        budget = parse_vnd_text(user_message)

        has_task = any(
            kw in folded
            for kw in (
                "nhac viec",
                "nhac toi",
                "tao nhac",
                "lich nhac",
                "nhac ",
                "viec",
                "task",
                "lich",
                "todo",
                "reminder",
                "ghi nho",
            )
        )
        has_explicit_payment_action = any(
            kw in folded
            for kw in (
                "de xuat thanh toan",
                "payment review",
                "duyet chi",
                "checkout",
                "guardian",
                "proposal",
                "chuyen khoan",
                "xac nhan thanh toan",
            )
        )
        has_payment_phrase = any(
            kw in folded
            for kw in ("thanh toan", "pay", "tra tien")
        )
        # "Nhắc việc thanh toán hóa đơn..." is a personal reminder unless explicit checkout/proposal is requested
        has_payment = has_explicit_payment_action or (
            has_payment_phrase and not has_task
        )

        has_sales = any(
            kw in folded
            for kw in (
                "bao gia",
                "merchant",
                "nha ban",
                "a2a",
                "ton kho",
                "kiem tra kho",
                "kho hang",
                "quote",
                "don nhap",
                "tao don",
                "khach hang",
                "cho khach",
                "soan phan hoi",
                "soan ban nhap tin nhan",
                "soan ban nhap",
                "phan hoi khach",
            )
        )
        has_buy = any(
            kw in folded
            for kw in (
                "mua",
                "tim",
                "goi y",
                "ban phim",
                "chuot",
                "tai nghe",
                "man hinh",
                "laptop",
                "san pham",
                "dat hang",
                "shop",
            )
        ) or ("kb-" in folded and not has_sales)
        has_finance = any(
            kw in folded
            for kw in ("ngan sach", "chi tieu", "han muc", "so du", "budget", "finance", "con lai")
        )

        # Detect vague demonstrative references with no concrete product, SKU, budget, or action target
        has_vague_ref = any(
            kw in folded
            for kw in ("cai do", "mon kia", "mon do", "thu do", "cai kia", "cai nay")
        )
        has_concrete_product = any(
            kw in folded
            for kw in (
                "ban phim",
                "chuot",
                "tai nghe",
                "man hinh",
                "laptop",
                "keyboard",
                "mouse",
                "kb-",
                "san pham",
                "phu kien",
                "hoa don",
            )
        )
        if (
            (has_vague_ref or any(kw in folded for kw in ("chot giup", "mua giup", "dat giup")))
            and not has_concrete_product
            and budget is None
            and not has_sales
            and not has_finance
            and not has_payment
            and not has_task
        ):
            return DecisionRouteResult(
                intent="clarify",
                target_agents=[],
                requires_clarification=True,
                clarification_question_vi="Bạn muốn mua hoặc xử lý sản phẩm/đơn hàng cụ thể nào và ngân sách tối đa bao nhiêu?",
                budget_vnd=budget,
                confidence=0.72,
                model_id=self.model_id,
                provider_mode="mock",
            )

        agents: list[Any] = []
        if has_buy:
            agents.append("shopping")
        if has_sales or (has_buy and has_payment):
            agents.append("sales")
        if has_finance or budget is not None:
            agents.append("finance")
        if has_payment:
            agents.append("payment")
        if has_task:
            agents.append("personal")

        # Deduplicate preserving order
        dedup_agents = list(dict.fromkeys(agents))

        if not dedup_agents:
            if len(folded.strip()) < 4:
                return DecisionRouteResult(
                    intent="clarify",
                    target_agents=[],
                    requires_clarification=True,
                    clarification_question_vi="Bạn muốn tìm mua sản phẩm, kiểm tra ngân sách hay tạo nhắc việc?",
                    budget_vnd=budget,
                    confidence=0.65,
                    model_id=self.model_id,
                    provider_mode="mock",
                )
            return DecisionRouteResult(
                intent="knowledge_qa",
                target_agents=[],
                requires_clarification=False,
                budget_vnd=budget,
                confidence=0.72,
                model_id=self.model_id,
                provider_mode="mock",
            )

        if has_payment:
            intent = "payment_checkout"
        elif has_buy:
            intent = "shopping"
        elif has_sales:
            intent = "sales_quote"
        elif has_finance or "finance" in dedup_agents:
            intent = "finance_summary"
        elif has_task:
            intent = "personal_task"
        else:
            intent = "knowledge_qa"

        return DecisionRouteResult(
            intent=intent,
            target_agents=dedup_agents,
            requires_clarification=False,
            budget_vnd=budget,
            confidence=0.88,
            model_id=self.model_id,
            provider_mode="mock",
        )

    async def embed_texts(self, texts: list[str]) -> EmbeddingResult:
        vectors = [
            deterministic_hash_embedding(t, dim=self.embedding_dim)
            for t in texts
        ]
        return EmbeddingResult(
            vectors=vectors,
            dimensions=self.embedding_dim,
            model_id="mock-hash-embed-v1",
            provider_mode="mock",
        )

    async def evaluate_grounding(
        self,
        *,
        question: str,
        draft_answer: str,
        evidence_snippets: list[str],
    ) -> JudgeVerdict:
        del question
        if not evidence_snippets:
            return JudgeVerdict(
                grounded=False,
                unsupported_claims=["Không có bằng chứng trích dẫn đi kèm"],
                suggested_action="abstain",
                reason_vi="Thiếu bằng chứng xác thực để khẳng định thông tin.",
                score=0.0,
                model_id=self.model_id,
                provider_mode="mock",
            )

        evidence_blob = _fold_vi(" ".join(evidence_snippets))
        ev_digits = {re.sub(r"[.,]", "", n) for n in _NUMBER_RE.findall(evidence_blob)}

        draft_numbers = _NUMBER_RE.findall(_fold_vi(draft_answer))
        unsupported: list[str] = []
        for raw_num in draft_numbers:
            normalized = re.sub(r"[.,]", "", raw_num)
            # Check significant numbers (>= 3 digits, e.g., prices/SKUs) appear in evidence
            if len(normalized) >= 3 and normalized not in ev_digits:
                unsupported.append(f"Số liệu '{raw_num}' không có trong bằng chứng")

        if unsupported:
            return JudgeVerdict(
                grounded=False,
                unsupported_claims=unsupported,
                suggested_action="repair",
                reason_vi="Phát hiện số liệu chưa được chứng minh từ bằng chứng đã truy xuất.",
                score=0.35,
                model_id=self.model_id,
                provider_mode="mock",
            )

        return JudgeVerdict(
            grounded=True,
            unsupported_claims=[],
            suggested_action="pass",
            reason_vi="Câu trả lời phù hợp với các bằng chứng đã truy xuất.",
            score=0.95,
            model_id=self.model_id,
            provider_mode="mock",
        )
