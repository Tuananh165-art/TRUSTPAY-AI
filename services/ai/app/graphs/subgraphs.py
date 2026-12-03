"""Domain subgraphs & ToolRegistry wiring for shopping, sales, finance, personal, payment, and RAG (A05/A06)."""

from __future__ import annotations

import hashlib
import re
import time
from datetime import datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from app.clients.guardian_client import GuardianClient
from app.clients.sales_a2a_client import SalesA2AClient
from app.core.contracts import (
    AgentFact,
    AgentMetrics,
    AgentProposalRef,
    AgentResult,
    ErrorEnvelope,
    EvidenceRef,
    QuoteSnapshot,
    RequestContext,
)
from app.core.redaction import redact_value
from app.evaluation.validators import extract_vnd_amounts
from app.memory.service import MemoryService
from app.rag.pipeline import (
    AgenticRAGPipeline,
    detect_prompt_injection,
    format_untrusted_evidence_xml,
)
from app.storage.base import RepositoryPort
from app.tools import finance_tools, payment_tools, personal_tools, sales_tools, shopping_tools
from app.tools.registry import ToolBudgetExceededError, ToolBudgetTracker, ToolRegistry

_SKU_RE = re.compile(r"\b([A-Z]{2,}[A-Z0-9]*(?:-[A-Z0-9]+)+)\b")
_ISO_DATE_RE = re.compile(r"\b\d{4}-\d{2}-\d{2}(?:T\d{2}:\d{2}(?::\d{2})?(?:Z|[+-]\d{2}:\d{2})?)?\b")
_TOMORROW_TIME_RE = re.compile(
    r"\bngày mai\s+(?:lúc\s+)?([01]\d|2[0-3]):([0-5]\d)\b"
    r"|\b([01]\d|2[0-3]):([0-5]\d)\s+ngày mai\b"
)


class _SearchCatalogArgs(BaseModel):
    query: str = ""
    max_price_vnd: int | None = None


class _GetProductArgs(BaseModel):
    product_id: str


class _DraftCartArgs(BaseModel):
    items: list[dict[str, Any]]
    quote_id: str | None = None
    idempotency_key: str | None = None


class _SearchMerchantKBArgs(BaseModel):
    query: str
    limit: int = 5


class _GetInventoryArgs(BaseModel):
    sku: str | None = None


class _DraftOrderArgs(BaseModel):
    quote_id: str | None = None
    items: list[dict[str, Any]]
    merchant_id: str | None = None
    idempotency_key: str | None = None


class _LedgerSummaryArgs(BaseModel):
    month: str | None = None


class _AffordabilityArgs(BaseModel):
    amount_vnd: int
    per_tx_cap_vnd: int = 1_500_000
    month: str | None = None


class _EmptyArgs(BaseModel):
    pass


class _DraftTaskArgs(BaseModel):
    title: str
    due_at_iso: str | None = None
    tz: str = "Asia/Ho_Chi_Minh"
    description: str = ""
    source_order_id: str | None = None
    idempotency_key: str | None = None


class _DraftPaymentProposalArgs(BaseModel):
    order_id: str
    quote_ref: str | None = None
    idempotency_key: str | None = None


class _RagRetrieveArgs(BaseModel):
    query: str
    namespaces: list[str] | None = None
    include_public: bool = True
    allow_web_fallback: bool = True
    pack_top_k: int = 5


def build_default_tool_registry(
    repo: RepositoryPort,
    rag_pipeline: AgenticRAGPipeline,
    guardian_client: GuardianClient,
    *,
    per_agent_max_calls: int = 4,
    global_max_calls: int = 12,
) -> ToolRegistry:
    """Register all typed domain tools with strict action_class and per-agent allowlists."""
    registry = ToolRegistry(
        per_agent_max_calls=per_agent_max_calls,
        global_max_calls=global_max_calls,
    )

    # Shopping tools
    registry.register(
        name="shopping_search_catalog",
        description="Search tenant-authorized product catalog with fee-inclusive integer VND prices.",
        action_class="READ",
        allowed_agents={"shopping"},
        input_model=_SearchCatalogArgs,
        handler=lambda ctx, args: shopping_tools.search_catalog(
            ctx, repo, query=args.query, max_price_vnd=args.max_price_vnd
        ),
    )
    registry.register(
        name="shopping_get_product",
        description="Fetch single tenant-authorized product details.",
        action_class="READ",
        allowed_agents={"shopping"},
        input_model=_GetProductArgs,
        handler=lambda ctx, args: shopping_tools.get_product(ctx, repo, args.product_id),
    )
    registry.register(
        name="shopping_draft_cart",
        description="Create a DRAFT order from selected items (never pays).",
        action_class="PROPOSE",
        allowed_agents={"shopping", "payment"},
        input_model=_DraftCartArgs,
        handler=lambda ctx, args: shopping_tools.draft_cart(
            ctx,
            repo,
            args.items,
            quote_id=args.quote_id,
            idempotency_key=args.idempotency_key,
        ),
    )

    # Sales tools
    registry.register(
        name="sales_search_merchant_kb",
        description="Search merchant catalog & policies within caller ACL.",
        action_class="READ",
        allowed_agents={"sales", "shopping"},
        input_model=_SearchMerchantKBArgs,
        handler=lambda ctx, args: sales_tools.search_merchant_kb(
            ctx, repo, args.query, limit=args.limit
        ),
    )
    registry.register(
        name="sales_get_inventory",
        description="Read merchant inventory (strictly merchant/reviewer role).",
        action_class="READ",
        allowed_agents={"sales"},
        input_model=_GetInventoryArgs,
        handler=lambda ctx, args: sales_tools.get_inventory(ctx, repo, sku=args.sku),
    )
    registry.register(
        name="sales_draft_order",
        description="Create a DRAFT order with reply preview (never confirms or pays).",
        action_class="PROPOSE",
        allowed_agents={"sales", "payment"},
        input_model=_DraftOrderArgs,
        handler=lambda ctx, args: sales_tools.draft_order(
            ctx,
            repo,
            args.quote_id,
            args.items,
            merchant_id=args.merchant_id,
            idempotency_key=args.idempotency_key,
        ),
    )

    # Finance tools
    registry.register(
        name="finance_get_ledger_summary",
        description="Read deterministic integer VND budget, spent, reserved, available, and per_tx_cap.",
        action_class="READ",
        allowed_agents={"finance", "payment"},
        input_model=_LedgerSummaryArgs,
        handler=lambda ctx, args: finance_tools.get_ledger_summary(
            ctx, repo, month=args.month
        ),
    )
    registry.register(
        name="finance_calculate_affordability",
        description="Deterministically check whether an integer VND amount fits budget and per-tx cap.",
        action_class="READ",
        allowed_agents={"finance", "payment"},
        input_model=_AffordabilityArgs,
        handler=lambda ctx, args: finance_tools.calculate_affordability(
            ctx,
            repo,
            args.amount_vnd,
            per_tx_cap_vnd=args.per_tx_cap_vnd,
            month=args.month,
        ),
    )

    # Personal tools
    registry.register(
        name="personal_list_tasks",
        description="List personal tasks belonging to caller.",
        action_class="READ",
        allowed_agents={"personal"},
        input_model=_EmptyArgs,
        handler=lambda ctx, _args: personal_tools.list_tasks(ctx, repo),
    )
    registry.register(
        name="personal_list_reminders",
        description="List personal reminders belonging to caller.",
        action_class="READ",
        allowed_agents={"personal"},
        input_model=_EmptyArgs,
        handler=lambda ctx, _args: personal_tools.list_reminders(ctx, repo),
    )
    registry.register(
        name="personal_draft_task",
        description="Create a DRAFT personal task awaiting user confirmation.",
        action_class="PROPOSE",
        allowed_agents={"personal"},
        input_model=_DraftTaskArgs,
        handler=lambda ctx, args: personal_tools.draft_task(
            ctx,
            repo,
            args.title,
            due_at_iso=args.due_at_iso,
            tz=args.tz,
            description=args.description,
            source_order_id=args.source_order_id,
            idempotency_key=args.idempotency_key,
        ),
    )

    # Payment tools (PROPOSE / READ only — strictly NO PAYMENT_EXECUTE)
    registry.register(
        name="payment_list_orders",
        description="List caller orders.",
        action_class="READ",
        allowed_agents={"payment"},
        input_model=_EmptyArgs,
        handler=lambda ctx, _args: payment_tools.list_orders(ctx, repo),
    )
    registry.register(
        name="payment_draft_proposal",
        description="Draft an immutable server-hashed PaymentProposal via GuardianClient (0 provider calls).",
        action_class="PROPOSE",
        allowed_agents={"payment"},
        input_model=_DraftPaymentProposalArgs,
        handler=lambda ctx, args: payment_tools.draft_payment_proposal(
            ctx,
            repo,
            guardian_client,
            args.order_id,
            quote_ref=args.quote_ref,
            idempotency_key=args.idempotency_key,
        ),
    )

    # RAG tool
    registry.register(
        name="rag_hybrid_retrieve",
        description="Run ACL-enforced hybrid RAG retrieval with optional bounded public Tavily fallback.",
        action_class="READ",
        allowed_agents={"rag_faq", "shopping", "finance", "sales"},
        input_model=_RagRetrieveArgs,
        handler=lambda ctx, args: rag_pipeline.run(
            ctx,
            args.query,
            namespaces=args.namespaces,
            include_public=args.include_public,
            allow_web_fallback=args.allow_web_fallback,
            pack_top_k=args.pack_top_k,
        ),
    )

    return registry


def _to_evidence_dict(ev: EvidenceRef | dict[str, Any]) -> dict[str, Any]:
    if isinstance(ev, EvidenceRef):
        return ev.model_dump(mode="json")
    return EvidenceRef.model_validate(ev).model_dump(mode="json")


def _to_fact_obj(fact: AgentFact | dict[str, Any]) -> AgentFact:
    return fact if isinstance(fact, AgentFact) else AgentFact.model_validate(fact)


def _to_proposal_ref(prop: AgentProposalRef | dict[str, Any]) -> AgentProposalRef:
    return prop if isinstance(prop, AgentProposalRef) else AgentProposalRef.model_validate(prop)


_CONVERSATIONAL_CLAUSE_SPLIT_RE = re.compile(
    r"(?:,\s*(?:xem|kiểm tra|kiem tra|tạo|tao|lập|lap|nhắc|nhac|mua giúp|mua giup|đặt|dat)\b"
    r"|\s+và\s+(?:xem|kiểm tra|kiem tra|nhắc|nhac|tạo|tao|lập|lap)\b)",
    re.IGNORECASE,
)
_LEADING_SHOPPING_PREFIX_RE = re.compile(
    r"^(?:hãy|hay|vui lòng|vui long|làm ơn|lam on|tìm kiếm|tim kiem|tìm mua|tim mua|"
    r"tìm|tim|mua|gợi ý|goi y|tư vấn|tu van|báo giá|bao gia|xem|"
    r"cho\s+(?:tôi|mình|em|anh|chị)|giúp\s+(?:tôi|mình|em|anh|chị)|"
    r"tôi muốn|minh muon|cần mua|can mua)\s+",
    re.IGNORECASE,
)
_TRAILING_BUDGET_RE = re.compile(
    r"\s*(?:với\s+)?(?:dưới|duoi|tầm|tam|khoảng|khoang|tối đa|toi da|ngân sách|ngan sach|"
    r"giá\s+(?:dưới|tầm|khoảng))\s+\d[\d.,\s]*"
    r"(?:triệu|trieu|tr|củ|cu|nghìn|nghin|ngàn|ngan|k|vnđ|vnd|đồng|dong|đ|₫)?\b.*$",
    re.IGNORECASE,
)
_TRAILING_WEB_SUFFIX_RE = re.compile(
    r"\s*(?:kèm|kem|cùng|cung|và|va|có|co)?\s*"
    r"(?:(?:link|đường\s+dẫn|duong\s+dan|url)\s+(?:mua(?:\s+hàng)?|bán|sản\s+phẩm|tham\s+khảo)|"
    r"trên\s+(?:web|mạng|mang|google|online|sàn)|qua\s+(?:web|google))(?:\s+(?:trên\s+(?:web|google)|online))?\s*$",
    re.IGNORECASE,
)


_BROADER_PRODUCT_KEYWORDS = (
    "tai nghe",
    "headphone",
    "earphone",
    "loa",
    "speaker",
    "màn hình",
    "man hinh",
    "monitor",
    "laptop",
    "macbook",
    "điện thoại",
    "dien thoai",
    "smartphone",
    "iphone",
    "phụ kiện",
    "phu kien",
    "sạc",
    "sac",
    "charger",
    "webcam",
    "camera",
    "ổ cứng",
    "o cung",
    "ssd",
    "ram",
    "ghế",
    "ghe",
)


def _extract_product_query(normalized_input: str) -> str:
    lowered = normalized_input.lower()
    if "bàn phím" in lowered or "ban phim" in lowered or "keyboard" in lowered:
        return "bàn phím"
    if "chuột" in lowered or "chuot" in lowered or "mouse" in lowered:
        return "chuột"
    has_broader_kw = any(kw in lowered for kw in _BROADER_PRODUCT_KEYWORDS)
    if not has_broader_kw:
        skus = _SKU_RE.findall(normalized_input)
        if skus:
            return skus[0]

    cleaned = _CONVERSATIONAL_CLAUSE_SPLIT_RE.split(normalized_input, maxsplit=1)[0].strip()
    while True:
        updated = _LEADING_SHOPPING_PREFIX_RE.sub("", cleaned).strip(" ,.-:")
        if updated == cleaned:
            break
        cleaned = updated
    cleaned = _TRAILING_BUDGET_RE.sub("", cleaned).strip(" ,.-:")
    cleaned = _TRAILING_WEB_SUFFIX_RE.sub("", cleaned).strip(" ,.-:")
    if cleaned:
        return cleaned[:120]
    return normalized_input.strip()[:120]


class DomainStepExecutor:
    """Executes individual domain subgraph steps with ToolRegistry budgets and untrusted evidence tagging."""

    def __init__(
        self,
        *,
        repo: RepositoryPort,
        tool_registry: ToolRegistry,
        sales_a2a_client: SalesA2AClient | None = None,
        memory_service: MemoryService | None = None,
        rag_pipeline: AgenticRAGPipeline | None = None,
    ) -> None:
        self._repo = repo
        self._registry = tool_registry
        self._sales_a2a = sales_a2a_client
        self._memory = memory_service
        self._rag = rag_pipeline

    async def execute_step(
        self,
        ctx: RequestContext,
        step: dict[str, Any],
        *,
        normalized_input: str,
        parsed_budget_vnd: int | None,
        budget_tracker: ToolBudgetTracker,
        prior_results: dict[str, dict[str, Any]] | None = None,
        prior_evidence: dict[str, dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        agent_id = str(step["agent_id"])
        step_id = str(step["step_id"])
        started = time.perf_counter()

        try:
            if agent_id == "shopping":
                return await self._run_shopping(
                    ctx,
                    step_id=step_id,
                    normalized_input=normalized_input,
                    parsed_budget_vnd=parsed_budget_vnd,
                    budget_tracker=budget_tracker,
                    started=started,
                )
            if agent_id == "sales":
                return await self._run_sales(
                    ctx,
                    step_id=step_id,
                    normalized_input=normalized_input,
                    parsed_budget_vnd=parsed_budget_vnd,
                    budget_tracker=budget_tracker,
                    started=started,
                )
            if agent_id == "finance":
                return await self._run_finance(
                    ctx,
                    step_id=step_id,
                    normalized_input=normalized_input,
                    parsed_budget_vnd=parsed_budget_vnd,
                    budget_tracker=budget_tracker,
                    started=started,
                )
            if agent_id == "rag_faq":
                return await self._run_rag_faq(
                    ctx,
                    step_id=step_id,
                    normalized_input=normalized_input,
                    budget_tracker=budget_tracker,
                    started=started,
                )
            if agent_id == "payment":
                return await self._run_payment(
                    ctx,
                    step_id=step_id,
                    normalized_input=normalized_input,
                    parsed_budget_vnd=parsed_budget_vnd,
                    budget_tracker=budget_tracker,
                    prior_results=prior_results or {},
                    prior_evidence=prior_evidence or {},
                    started=started,
                )
            if agent_id == "personal":
                return await self._run_personal(
                    ctx,
                    step_id=step_id,
                    normalized_input=normalized_input,
                    budget_tracker=budget_tracker,
                    prior_results=prior_results or {},
                    started=started,
                )
            raise ValueError(f"Unsupported agent_id: {agent_id}")
        except ToolBudgetExceededError as exc:
            latency_ms = int((time.perf_counter() - started) * 1000)
            res = AgentResult(
                request_id=ctx.request_id,
                step_id=step_id,
                agent_id="orchestrator" if agent_id == "rag_faq" else agent_id,  # type: ignore[arg-type]
                status="degraded",
                summary=f"Vượt ngân sách gọi công cụ cho bước {agent_id}.",
                facts=[],
                evidence=[],
                proposals=[],
                missing_fields=[],
                warnings=[exc.message],
                errors=[
                    ErrorEnvelope(
                        code=exc.code,
                        message=exc.message,
                        request_id=ctx.request_id,
                        details=exc.details,
                    )
                ],
                metrics=AgentMetrics(latency_ms=latency_ms, tool_calls=0, fallback_used=True),
            )
            return {
                "agent_result": res.model_dump(mode="json"),
                "evidence_by_id": {},
                "proposals_by_id": {},
                "degraded": True,
                "tool_calls": 0,
                "errors": [res.errors[0].model_dump(mode="json")],
            }
        except Exception as exc:
            latency_ms = int((time.perf_counter() - started) * 1000)
            err = ErrorEnvelope(
                code=getattr(exc, "code", type(exc).__name__),
                message=str(redact_value(str(exc))) or f"Step {agent_id} failed",
                request_id=ctx.request_id,
            )
            res = AgentResult(
                request_id=ctx.request_id,
                step_id=step_id,
                agent_id="orchestrator" if agent_id == "rag_faq" else agent_id,  # type: ignore[arg-type]
                status="failed",
                summary=f"Bước {agent_id} gặp lỗi: {err.message}",
                facts=[],
                evidence=[],
                proposals=[],
                missing_fields=[],
                warnings=[],
                errors=[err],
                metrics=AgentMetrics(latency_ms=latency_ms, tool_calls=0, fallback_used=True),
            )
            return {
                "agent_result": res.model_dump(mode="json"),
                "evidence_by_id": {},
                "proposals_by_id": {},
                "degraded": True,
                "tool_calls": 0,
                "errors": [err.model_dump(mode="json")],
            }

    async def _run_shopping(
        self,
        ctx: RequestContext,
        *,
        step_id: str,
        normalized_input: str,
        parsed_budget_vnd: int | None,
        budget_tracker: ToolBudgetTracker,
        started: float,
    ) -> dict[str, Any]:
        query = _extract_product_query(normalized_input)
        tool_calls = 0
        fallback_used = False
        warnings: list[str] = []
        facts: list[AgentFact] = []
        ev_list: list[EvidenceRef] = []

        # 1. Local catalog search via ToolRegistry
        cat_res = await self._registry.invoke(
            ctx=ctx,
            agent_id="shopping",
            tool_name="shopping_search_catalog",
            raw_args={"query": query, "max_price_vnd": parsed_budget_vnd},
            budget_tracker=budget_tracker,
        )
        tool_calls += 1
        ev_list.extend(
            ev if isinstance(ev, EvidenceRef) else EvidenceRef.model_validate(ev)
            for ev in cat_res.get("evidence", [])
        )
        facts.extend(_to_fact_obj(f) for f in cat_res.get("facts", []))
        warnings.extend(cat_res.get("warnings", []))

        # If max_price_vnd filter returned < 3 items, also include unfiltered matches (up to 3 total)
        # so UI & evaluator can display over-cap alternatives (e.g. KB-PRO-02 at 1,510,000 VND).
        items = list(cat_res.get("items", []))
        if len(items) < 3 and parsed_budget_vnd is not None:
            fallback_cat = await self._registry.invoke(
                ctx=ctx,
                agent_id="shopping",
                tool_name="shopping_search_catalog",
                raw_args={"query": query, "max_price_vnd": None},
                budget_tracker=budget_tracker,
            )
            tool_calls += 1
            seen_skus = {it["sku"] for it in items}
            for extra_it in fallback_cat.get("items", []):
                if extra_it["sku"] not in seen_skus and len(items) < 3:
                    items.append(extra_it)
                    seen_skus.add(extra_it["sku"])
            ev_list.extend(
                ev if isinstance(ev, EvidenceRef) else EvidenceRef.model_validate(ev)
                for ev in fallback_cat.get("evidence", [])
            )
            facts.extend(_to_fact_obj(f) for f in fallback_cat.get("facts", []))

        # 2. Try optional remote Sales A2A peer (falls back cleanly when peer server isn't running)
        a2a_quotes_by_sku: dict[str, QuoteSnapshot] = {}
        if self._sales_a2a is not None:
            try:
                a2a_res = await self._sales_a2a.request_catalog_quote(
                    tenant_id=ctx.tenant_id,
                    query=query,
                    max_price_vnd=None,
                    request_id=ctx.request_id,
                    step_id=step_id,
                )
                ev_list.extend(a2a_res.evidence)
                for q in a2a_res.quotes:
                    a2a_quotes_by_sku[q.sku] = q
                    facts.append(
                        AgentFact(
                            key=f"a2a_quote_total_vnd:{q.sku}",
                            value=q.total_vnd,
                            unit="VND",
                            evidence_ids=[q.source_evidence_id],
                        )
                    )
            except Exception as exc:
                fallback_used = True
                warnings.append(
                    "sales_a2a_timeout"
                    if getattr(exc, "code", None) == "A2A_TIMEOUT"
                    else "sales_a2a_unavailable"
                )

        # Build up to 3 typed QuoteSnapshots for SSE payload.quotes (preferring A2A quotes when available)
        quote_snapshots: list[dict[str, Any]] = []
        default_exp = (datetime.now(timezone.utc) + timedelta(minutes=30)).isoformat()
        for it in items[:3]:
            sku = it["sku"]
            if sku in a2a_quotes_by_sku:
                quote_snapshots.append(a2a_quotes_by_sku[sku].model_dump(mode="json"))
                continue
            merchant_display = it.get("merchant_ref", "")
            merchant_masked = it.get("merchant_ref", "")
            try:
                merch = await self._repo.get_merchant(ctx.tenant_id, it["merchant_ref"])
                merchant_display = merch.display_name
                merchant_masked = merch.masked_account_ref
            except Exception:
                pass
            q_id = f"quote-{sku.lower()}"
            q_hash = "sha256:" + hashlib.sha256(
                f"{q_id}:{it['version']}:{it['total_vnd']}".encode("utf-8")
            ).hexdigest()
            snap = QuoteSnapshot(
                quote_id=q_id,
                quote_version=int(it.get("version", 1)),
                tenant_id=it["tenant_id"],
                merchant_ref=it["merchant_ref"],
                merchant_display_name=merchant_display,
                merchant_masked_id=merchant_masked,
                sku=sku,
                product_name=it["name"],
                quantity=1,
                unit_price_vnd=int(it["unit_price_vnd"]),
                fee_vnd=int(it["fee_vnd"]),
                total_vnd=int(it["total_vnd"]),
                currency="VND",
                stock_available=int(it["stock_available"]),
                expires_at=default_exp,
                source_evidence_id=it["evidence_id"],
                a2a_task_id=None,
                quote_hash=q_hash,
            )
            quote_snapshots.append(snap.model_dump(mode="json"))

        # 3. Policy/shipping RAG check (internal only, no web fallback needed here)
        rag_res = await self._registry.invoke(
            ctx=ctx,
            agent_id="shopping",
            tool_name="rag_hybrid_retrieve",
            raw_args={
                "query": f"chính sách sản phẩm {query}",
                "namespaces": ["merchant_catalog", "public_faq"],
                "allow_web_fallback": False,
                "pack_top_k": 3,
            },
            budget_tracker=budget_tracker,
        )
        tool_calls += 1
        ev_list.extend(rag_res.evidence)
        if getattr(rag_res, "injection_detected", False):
            warnings.extend(rag_res.injection_warnings)

        # 4. Optional live web / Google product search via Tavily
        web_products: list[dict[str, Any]] = []
        google_shopping_url: str | None = None
        tavily_tool = (
            getattr(self._rag, "tavily_tool", None)
            or getattr(self._rag, "_tavily_tool", None)
            if self._rag is not None
            else None
        )
        if tavily_tool is not None:
            try:
                web_res = await tavily_tool.search_products(
                    query,
                    max_price_vnd=parsed_budget_vnd,
                    tenant_id=ctx.tenant_id,
                    locale=ctx.locale,
                )
                tool_calls += 1
                web_products = list(web_res.get("items") or [])
                google_shopping_url = web_res.get("google_shopping_url")
                for ev in web_res.get("evidence") or []:
                    ev_list.append(
                        ev if isinstance(ev, EvidenceRef) else EvidenceRef.model_validate(ev)
                    )
                if web_res.get("status") == "degraded":
                    warnings.append("tavily_web_search_degraded")
            except Exception:
                fallback_used = True
                warnings.append("tavily_web_search_unavailable")

        # Wrap all untrusted/retrieved evidence in <untrusted_evidence> boundary
        _, xml_warnings = format_untrusted_evidence_xml(ev_list)
        if xml_warnings:
            warnings.extend(xml_warnings)

        # Deduplicate evidence preserving order
        ev_by_id = {ev.id: ev.model_dump(mode="json") for ev in ev_list}
        dedup_ev = [EvidenceRef.model_validate(v) for v in ev_by_id.values()]

        quote_lines = []
        for quote in quote_snapshots:
            total = quote["total_vnd"]
            limit_note = (
                " · vượt mức bạn yêu cầu"
                if parsed_budget_vnd is not None and total > parsed_budget_vnd
                else ""
            )
            amount = f"{total:,}".replace(",", ".")
            quote_lines.append(
                f"- **{quote['sku']}** — {amount} VND · tồn kho: {quote['stock_available']}"
                f"{limit_note} [{quote['source_evidence_id']}]"
            )

        if quote_lines:
            summary = "\n".join(quote_lines)
        elif web_products:
            url_to_ev_id = {
                ev.source_uri: ev.id
                for ev in dedup_ev
                if ev.source_type == "web_search"
            }
            web_lines: list[str] = []
            for idx, wp in enumerate(web_products[:5]):
                wp_url = str(wp.get("url") or "").strip()
                wp_title = str(wp.get("title") or wp_url).strip().replace("[", "(").replace("]", ")")
                wp_domain = str(wp.get("domain") or "").strip()
                if detect_prompt_injection(wp_title):
                    wp_title = f"Sản phẩm tham khảo trên {wp_domain or 'web'}"
                ev_id = url_to_ev_id.get(wp_url)
                price_hint = wp.get("price_hint_vnd")
                valid_price = (
                    price_hint
                    if isinstance(price_hint, int) and not isinstance(price_hint, bool) and ev_id
                    else None
                )
                title_amts = extract_vnd_amounts(wp_title)
                if any(a != valid_price for a in title_amts):
                    wp_title = f"Sản phẩm {query}".replace("[", "(").replace("]", ")")
                price_part = ""
                if valid_price is not None and ev_id:
                    facts.append(
                        AgentFact(
                            key=f"web_price_hint_vnd:{idx}",
                            value=valid_price,
                            unit="VND",
                            evidence_ids=[ev_id],
                        )
                    )
                    price_str = f"{valid_price:,}".replace(",", ".")
                    price_part = f" · ~{price_str} VND"
                domain_part = f" ({wp_domain})" if wp_domain else ""
                cite_part = f" [{ev_id}]" if ev_id else ""
                if ev_id and wp_url:
                    facts.append(
                        AgentFact(
                            key=f"web_url:{idx}",
                            value=wp_url,
                            unit="url",
                            evidence_ids=[ev_id],
                        )
                    )
                web_lines.append(
                    f"- [{wp_title}]({wp_url}){domain_part}{price_part}{cite_part}"
                )
            if google_shopping_url:
                first_web_ev = next(iter(url_to_ev_id.values()), None)
                cite_g = ""
                if first_web_ev:
                    facts.append(
                        AgentFact(
                            key="google_shopping_url",
                            value=google_shopping_url,
                            unit="url",
                            evidence_ids=[first_web_ev],
                        )
                    )
                    cite_g = f" [{first_web_ev}]"
                web_lines.append(
                    f"- [Tìm thêm trên Google Shopping]({google_shopping_url}){cite_g}"
                )
            summary = (
                f"Dưới đây là {len(web_products)} gợi ý sản phẩm từ Web / Google cho “{query}” "
                "(nguồn web tham khảo):\n" + "\n".join(web_lines)
            )
        else:
            summary = "Chưa tìm thấy báo giá trong danh mục."
        if self._memory and quote_snapshots:
            preferences = await self._memory.list_memories(ctx, scope="preference")
            saved_skus = {
                value.strip().upper()
                for memory in preferences
                if memory.memory_key == "preferred_sku" and memory.consent_recorded_at
                and isinstance(value := memory.memory_value.get("value"), str)
            }
            matched = [q["sku"] for q in quote_snapshots if q["sku"] in saved_skus]
            warnings.extend(f"saved_preference_sku:{sku}" for sku in matched)
        latency_ms = int((time.perf_counter() - started) * 1000)
        res = AgentResult(
            request_id=ctx.request_id,
            step_id=step_id,
            agent_id="shopping",
            status="completed",
            summary=summary,
            facts=facts,
            evidence=dedup_ev,
            proposals=[],
            missing_fields=[],
            warnings=list(dict.fromkeys(warnings)),
            errors=[],
            metrics=AgentMetrics(
                latency_ms=latency_ms,
                tool_calls=tool_calls,
                fallback_used=fallback_used,
            ),
        )
        out: dict[str, Any] = {
            "agent_result": res.model_dump(mode="json"),
            "evidence_by_id": ev_by_id,
            "proposals_by_id": {},
            "degraded": fallback_used,
            "tool_calls": tool_calls,
            "errors": [],
            "catalog_items": items,
            "quotes": quote_snapshots,
        }
        if tavily_tool is not None and (web_products or google_shopping_url):
            out["web_products"] = web_products
            if google_shopping_url:
                out["google_shopping_url"] = google_shopping_url
        return out

    async def _run_sales(
        self,
        ctx: RequestContext,
        *,
        step_id: str,
        normalized_input: str,
        parsed_budget_vnd: int | None,
        budget_tracker: ToolBudgetTracker,
        started: float,
    ) -> dict[str, Any]:
        query = _extract_product_query(normalized_input)
        tool_calls = 0
        fallback_used = False
        ev_list: list[EvidenceRef] = []
        facts: list[AgentFact] = []
        warnings: list[str] = []

        kb_res = await self._registry.invoke(
            ctx=ctx,
            agent_id="sales",
            tool_name="sales_search_merchant_kb",
            raw_args={"query": query, "limit": 4},
            budget_tracker=budget_tracker,
        )
        tool_calls += 1
        ev_list.extend(
            ev if isinstance(ev, EvidenceRef) else EvidenceRef.model_validate(ev)
            for ev in kb_res.get("evidence", [])
        )

        # Also attempt Sales A2A quote lookup if configured, falling back to local inventory/catalog
        if self._sales_a2a is not None:
            try:
                a2a_res = await self._sales_a2a.request_catalog_quote(
                    tenant_id=ctx.tenant_id,
                    query=query,
                    max_price_vnd=parsed_budget_vnd,
                    request_id=ctx.request_id,
                    step_id=step_id,
                )
                ev_list.extend(a2a_res.evidence)
                for q in a2a_res.quotes:
                    facts.append(
                        AgentFact(
                            key=f"sales_quote_total_vnd:{q.sku}",
                            value=q.total_vnd,
                            unit="VND",
                            evidence_ids=[q.source_evidence_id],
                        )
                    )
            except Exception as exc:
                fallback_used = True
                warnings.append(
                    "sales_a2a_timeout"
                    if getattr(exc, "code", None) == "A2A_TIMEOUT"
                    else "sales_a2a_unavailable"
                )

        if ctx.role in {"merchant", "reviewer", "service"}:
            skus = _SKU_RE.findall(normalized_input)
            inv_res = await self._registry.invoke(
                ctx=ctx,
                agent_id="sales",
                tool_name="sales_get_inventory",
                raw_args={"sku": skus[0] if skus else None},
                budget_tracker=budget_tracker,
            )
            tool_calls += 1
            ev_list.extend(
                ev if isinstance(ev, EvidenceRef) else EvidenceRef.model_validate(ev)
                for ev in inv_res.get("evidence", [])
            )
            for it in inv_res.get("items", []):
                facts.append(
                    AgentFact(
                        key=f"inventory_stock:{it['sku']}",
                        value=int(it["stock_qty"]),
                        unit="units",
                        evidence_ids=[it["evidence_id"]],
                    )
                )

        _, xml_warnings = format_untrusted_evidence_xml(ev_list)
        if xml_warnings:
            warnings.extend(xml_warnings)

        ev_by_id = {ev.id: ev.model_dump(mode="json") for ev in ev_list}
        dedup_ev = [EvidenceRef.model_validate(v) for v in ev_by_id.values()]
        latency_ms = int((time.perf_counter() - started) * 1000)
        res = AgentResult(
            request_id=ctx.request_id,
            step_id=step_id,
            agent_id="sales",
            status="completed",
            summary=f"Đã truy xuất {len(dedup_ev)} bằng chứng bán hàng & chính sách từ merchant.",
            facts=facts,
            evidence=dedup_ev,
            proposals=[],
            missing_fields=[],
            warnings=warnings,
            errors=[],
            metrics=AgentMetrics(
                latency_ms=latency_ms,
                tool_calls=tool_calls,
                fallback_used=fallback_used,
            ),
        )
        return {
            "agent_result": res.model_dump(mode="json"),
            "evidence_by_id": ev_by_id,
            "proposals_by_id": {},
            "degraded": fallback_used,
            "tool_calls": tool_calls,
            "errors": [],
        }

    async def _run_finance(
        self,
        ctx: RequestContext,
        *,
        step_id: str,
        normalized_input: str,
        parsed_budget_vnd: int | None,
        budget_tracker: ToolBudgetTracker,
        started: float,
    ) -> dict[str, Any]:
        tool_calls = 0
        if parsed_budget_vnd is not None:
            fin_res = await self._registry.invoke(
                ctx=ctx,
                agent_id="finance",
                tool_name="finance_calculate_affordability",
                raw_args={"amount_vnd": parsed_budget_vnd},
                budget_tracker=budget_tracker,
            )
            tool_calls += 1
            summary_data = await self._registry.invoke(
                ctx=ctx,
                agent_id="finance",
                tool_name="finance_get_ledger_summary",
                raw_args={},
                budget_tracker=budget_tracker,
            )
            tool_calls += 1
        else:
            summary_data = await self._registry.invoke(
                ctx=ctx,
                agent_id="finance",
                tool_name="finance_get_ledger_summary",
                raw_args={},
                budget_tracker=budget_tracker,
            )
            tool_calls += 1
            fin_res = summary_data

        ev_list = [
            ev if isinstance(ev, EvidenceRef) else EvidenceRef.model_validate(ev)
            for ev in fin_res.get("evidence", [])
        ]
        facts = [_to_fact_obj(f) for f in fin_res.get("facts", [])]
        ev_by_id = {ev.id: ev.model_dump(mode="json") for ev in ev_list}

        if summary_data.get("empty_ledger"):
            summary = (
                "Sổ chi tiêu chưa có đủ dữ liệu để tính ngân sách khả dụng."
            )
        else:
            amounts = [
                f"{summary_data[field]:,}".replace(",", ".")
                for field in ("budget_vnd", "spent_vnd", "reserved_vnd", "available_vnd", "per_tx_cap_vnd")
            ]
            budget, spent, reserved, available, cap = amounts
            summary = (
                f"Ngân sách {budget} VND, đã chi {spent} VND và đang tạm giữ {reserved} VND. "
                f"Bạn còn **{available} VND** khả dụng. Hạn mức mỗi giao dịch là {cap} VND."
            )

        latency_ms = int((time.perf_counter() - started) * 1000)
        res = AgentResult(
            request_id=ctx.request_id,
            step_id=step_id,
            agent_id="finance",
            status="completed",
            summary=summary,
            facts=facts,
            evidence=ev_list,
            proposals=[],
            missing_fields=[],
            warnings=list(summary_data.get("warnings", [])),
            errors=[],
            metrics=AgentMetrics(latency_ms=latency_ms, tool_calls=tool_calls),
        )
        return {
            "agent_result": res.model_dump(mode="json"),
            "evidence_by_id": ev_by_id,
            "proposals_by_id": {},
            "degraded": False,
            "tool_calls": tool_calls,
            "errors": [],
            "finance_summary": summary_data,
        }

    async def _run_rag_faq(
        self,
        ctx: RequestContext,
        *,
        step_id: str,
        normalized_input: str,
        budget_tracker: ToolBudgetTracker,
        started: float,
    ) -> dict[str, Any]:
        rag_res = await self._registry.invoke(
            ctx=ctx,
            agent_id="rag_faq",
            tool_name="rag_hybrid_retrieve",
            raw_args={
                "query": normalized_input,
                "include_public": True,
                "allow_web_fallback": True,
                "pack_top_k": 5,
            },
            budget_tracker=budget_tracker,
        )
        tool_calls = 1
        ev_list = list(rag_res.evidence)
        _, xml_warnings = format_untrusted_evidence_xml(ev_list)
        warnings = list(dict.fromkeys([*rag_res.injection_warnings, *xml_warnings]))
        ev_by_id = {ev.id: ev.model_dump(mode="json") for ev in ev_list}

        status_val: Any = "abstained" if rag_res.status == "abstain" else "completed"
        summary = (
            "Tìm kiếm web công khai hiện không khả dụng."
            if rag_res.abstention_reason == "public_search_unavailable"
            else rag_res.answer_guidance_vi
            if rag_res.status == "abstain"
            else f"Đã truy xuất {len(ev_list)} đoạn bằng chứng liên quan."
        )

        latency_ms = int((time.perf_counter() - started) * 1000)
        res = AgentResult(
            request_id=ctx.request_id,
            step_id=step_id,
            agent_id="orchestrator",
            status=status_val,
            summary=summary,
            facts=[],
            evidence=ev_list,
            proposals=[],
            missing_fields=[],
            warnings=warnings,
            errors=[],
            metrics=AgentMetrics(latency_ms=latency_ms, tool_calls=tool_calls),
        )
        return {
            "agent_result": res.model_dump(mode="json"),
            "evidence_by_id": ev_by_id,
            "proposals_by_id": {},
            "degraded": False,
            "tool_calls": tool_calls,
            "errors": [],
        }

    async def _run_payment(
        self,
        ctx: RequestContext,
        *,
        step_id: str,
        normalized_input: str,
        parsed_budget_vnd: int | None,
        budget_tracker: ToolBudgetTracker,
        prior_results: dict[str, dict[str, Any]],
        prior_evidence: dict[str, dict[str, Any]],
        started: float,
    ) -> dict[str, Any]:
        """Draft an order + server-hashed Guardian PaymentProposal (0 provider calls!)."""
        tool_calls = 0
        skus = _SKU_RE.findall(normalized_input)
        target_sku = skus[0] if skus else None

        # Choose candidate SKU from prior shopping/finance results if not explicitly named
        finance_snap = None
        for step_res in prior_results.values():
            if step_res.get("agent_id") == "finance":
                facts_map = {f["key"]: f["value"] for f in step_res.get("facts", [])}
                if "available_vnd" in facts_map and "per_tx_cap_vnd" in facts_map:
                    finance_snap = facts_map

        if target_sku is None:
            products = await self._repo.list_products(
                ctx.tenant_id,
                query=_extract_product_query(normalized_input),
                max_total_vnd=parsed_budget_vnd,
                limit=10,
            )
            if not products:
                products = await self._repo.list_products(ctx.tenant_id, limit=10)

            eligible_prod = None
            for prod in products:
                cap_ok = (
                    finance_snap is None
                    or prod.total_vnd <= int(finance_snap["per_tx_cap_vnd"])
                )
                avail_ok = (
                    finance_snap is None
                    or prod.total_vnd <= int(finance_snap["available_vnd"])
                )
                if prod.stock_qty > 0 and cap_ok and avail_ok:
                    eligible_prod = prod
                    break
            chosen = eligible_prod or (products[0] if products else None)
            if chosen is not None:
                target_sku = chosen.sku

        if target_sku is None:
            latency_ms = int((time.perf_counter() - started) * 1000)
            res = AgentResult(
                request_id=ctx.request_id,
                step_id=step_id,
                agent_id="payment",
                status="clarify_required",
                summary="Chưa xác định được sản phẩm/SKU để tạo đề xuất thanh toán.",
                facts=[],
                evidence=[],
                proposals=[],
                missing_fields=["sku"],
                warnings=["Thiếu mã SKU hoặc báo giá để lập đề xuất thanh toán."],
                errors=[],
                metrics=AgentMetrics(latency_ms=latency_ms, tool_calls=tool_calls),
            )
            return {
                "agent_result": res.model_dump(mode="json"),
                "evidence_by_id": {},
                "proposals_by_id": {},
                "degraded": False,
                "tool_calls": tool_calls,
                "errors": [],
            }

        draft_res = await self._registry.invoke(
            ctx=ctx,
            agent_id="payment",
            tool_name="shopping_draft_cart",
            raw_args={
                "items": [{"product_id_or_sku": target_sku, "quantity": 1}],
                "idempotency_key": f"run:{ctx.request_id}:cart:{target_sku}",
            },
            budget_tracker=budget_tracker,
        )
        tool_calls += 1
        order_data = draft_res["order"]

        prop_res = await self._registry.invoke(
            ctx=ctx,
            agent_id="payment",
            tool_name="payment_draft_proposal",
            raw_args={
                "order_id": order_data["id"],
                "quote_ref": order_data.get("quote_id"),
                "idempotency_key": f"run:{ctx.request_id}:prop:{order_data['id']}",
            },
            budget_tracker=budget_tracker,
        )
        tool_calls += 1

        proposal = prop_res["proposal"]
        decision = prop_res["decision"]
        # Enforce hard invariant: provider_calls_made == 0 during AI orchestration
        provider_calls = int(decision.get("provider_calls_made", 0))
        if provider_calls != 0:
            raise RuntimeError(
                f"Invariant violation: provider_calls_made={provider_calls} during proposal drafting"
            )

        ev_list: list[EvidenceRef] = []
        for raw_ev in [*draft_res.get("evidence", []), *prop_res.get("evidence", [])]:
            ev_list.append(
                raw_ev if isinstance(raw_ev, EvidenceRef) else EvidenceRef.model_validate(raw_ev)
            )
        ev_by_id = {ev.id: ev.model_dump(mode="json") for ev in ev_list}

        prop_refs = [_to_proposal_ref(p) for p in prop_res.get("proposals", [])]
        facts = [
            AgentFact(
                key="proposal_total_vnd",
                value=int(proposal["total_vnd"]),
                unit="VND",
                evidence_ids=[ev_list[-1].id] if ev_list else [],
            ),
            AgentFact(
                key="guardian_decision",
                value=str(decision["decision"]),
                unit="enum",
                evidence_ids=[ev_list[-1].id] if ev_list else [],
            ),
            AgentFact(
                key="provider_call_count",
                value=0,
                unit="count",
                evidence_ids=[ev_list[-1].id] if ev_list else [],
            ),
        ]

        summary = (
            f"Đã tạo đề xuất thanh toán {proposal['proposal_id']} cho {target_sku} "
            f"({proposal['total_vnd']:,} VND, trạng thái {proposal['state']}, "
            f"Guardian: {decision['decision']}). Cần người dùng xác nhận trên Payment Review."
        ).replace(",", ".")

        latency_ms = int((time.perf_counter() - started) * 1000)
        res = AgentResult(
            request_id=ctx.request_id,
            step_id=step_id,
            agent_id="payment",
            status="completed",
            summary=summary,
            facts=facts,
            evidence=ev_list,
            proposals=prop_refs,
            missing_fields=[],
            warnings=[],
            errors=[],
            metrics=AgentMetrics(latency_ms=latency_ms, tool_calls=tool_calls),
        )
        return {
            "agent_result": res.model_dump(mode="json"),
            "evidence_by_id": ev_by_id,
            "proposals_by_id": {proposal["proposal_id"]: proposal},
            "degraded": False,
            "tool_calls": tool_calls,
            "errors": [],
        }

    async def _run_personal(
        self,
        ctx: RequestContext,
        *,
        step_id: str,
        normalized_input: str,
        budget_tracker: ToolBudgetTracker,
        prior_results: dict[str, dict[str, Any]],
        started: float,
    ) -> dict[str, Any]:
        lower = normalized_input.lower()
        tool_calls = 0

        if any(kw in lower for kw in ("danh sách", "xem nhắc", "liệt kê", "công việc của tôi")):
            list_res = await self._registry.invoke(
                ctx=ctx,
                agent_id="personal",
                tool_name="personal_list_tasks",
                raw_args={},
                budget_tracker=budget_tracker,
            )
            tool_calls += 1
            ev_list = [
                ev if isinstance(ev, EvidenceRef) else EvidenceRef.model_validate(ev)
                for ev in list_res.get("evidence", [])
            ]
            ev_by_id = {ev.id: ev.model_dump(mode="json") for ev in ev_list}
            latency_ms = int((time.perf_counter() - started) * 1000)
            res = AgentResult(
                request_id=ctx.request_id,
                step_id=step_id,
                agent_id="personal",
                status="completed",
                summary=f"Hiện có {list_res['count']} công việc trong danh sách của bạn.",
                facts=[],
                evidence=ev_list,
                proposals=[],
                missing_fields=[],
                warnings=[],
                errors=[],
                metrics=AgentMetrics(latency_ms=latency_ms, tool_calls=tool_calls),
            )
            return {
                "agent_result": res.model_dump(mode="json"),
                "evidence_by_id": ev_by_id,
                "proposals_by_id": {},
                "degraded": False,
                "tool_calls": tool_calls,
                "errors": [],
            }

        source_order_id = None
        for sr in prior_results.values():
            for prop in sr.get("proposals", []):
                if prop.get("type") == "order_draft":
                    source_order_id = prop.get("resource_ref")

        iso_match = _ISO_DATE_RE.search(normalized_input)
        due_iso = iso_match.group(0) if iso_match else None
        if due_iso is None and (tomorrow := _TOMORROW_TIME_RE.search(lower)):
            hour, minute = tomorrow.groups()[:2] if tomorrow[1] is not None else tomorrow.groups()[2:]
            local = datetime.now(ZoneInfo(ctx.timezone)) + timedelta(days=1)
            due_iso = local.replace(hour=int(hour), minute=int(minute), second=0, microsecond=0).isoformat()
        title = (
            "Kiểm tra bảo hành bàn phím"
            if "bảo hành" in lower and "bàn phím" in lower
            else "Theo dõi đơn hàng"
            if source_order_id or "bàn phím" in lower or "đơn" in lower
            else f"Nhắc việc: {normalized_input[:80]}"
        )
        draft_res = await self._registry.invoke(
            ctx=ctx,
            agent_id="personal",
            tool_name="personal_draft_task",
            raw_args={
                "title": title,
                "due_at_iso": due_iso,
                "tz": ctx.timezone,
                "source_order_id": source_order_id,
                "idempotency_key": f"run:{ctx.request_id}:task:{step_id}",
            },
            budget_tracker=budget_tracker,
        )
        tool_calls += 1
        ev_list = [
            ev if isinstance(ev, EvidenceRef) else EvidenceRef.model_validate(ev)
            for ev in draft_res.get("evidence", [])
        ]
        ev_by_id = {ev.id: ev.model_dump(mode="json") for ev in ev_list}
        prop_refs = [_to_proposal_ref(p) for p in draft_res.get("proposals", [])]
        task_obj = draft_res["task"]
        due_at = task_obj.get("due_at")
        schedule = (
            " Hạn dự kiến "
            + datetime.fromisoformat(due_at).astimezone(ZoneInfo(ctx.timezone)).strftime("%H:%M ngày %d/%m/%Y")
            + f" ({ctx.timezone})."
            if due_at else " Bạn có thể chọn thời gian trước khi xác nhận."
        )

        latency_ms = int((time.perf_counter() - started) * 1000)
        res = AgentResult(
            request_id=ctx.request_id,
            step_id=step_id,
            agent_id="personal",
            status="completed",
            summary=f"Đã chuẩn bị bản nháp “{task_obj['title']}”.{schedule} Lịch nhắc chưa được tạo.",
            facts=[],
            evidence=ev_list,
            proposals=prop_refs,
            missing_fields=[],
            warnings=[],
            errors=[],
            metrics=AgentMetrics(latency_ms=latency_ms, tool_calls=tool_calls),
        )
        return {
            "agent_result": res.model_dump(mode="json"),
            "evidence_by_id": ev_by_id,
            "proposals_by_id": {},
            "degraded": False,
            "tool_calls": tool_calls,
            "errors": [],
        }
