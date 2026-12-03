"""Bounded Tavily public web search tool with strict PII & private-query firewall."""

from __future__ import annotations

import asyncio
import re
import unicodedata
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.core.contracts import EvidenceRef
from app.core.errors import ValidationAppError
from app.core.redaction import redact_string
from app.core.telemetry import get_logger, log_event
from app.storage.cache import VersionedCache

_LOGGER = get_logger("trustpay.ai.rag.tavily")

MAX_TAVILY_RESULTS = 3
MAX_SNIPPET_CHARS = 1200


class TrustClass(str, Enum):
    TRUSTED_INTERNAL = "TRUSTED_INTERNAL"
    UNTRUSTED_WEB = "UNTRUSTED_WEB"
    UNTRUSTED_A2A_PEER = "UNTRUSTED_A2A_PEER"
    UNTRUSTED_USER_MEDIA = "UNTRUSTED_USER_MEDIA"


class TavilyFirewallError(ValidationAppError):
    """Raised when a query violates the Tavily PII / private-data firewall."""

    code = "TAVILY_FIREWALL_BLOCKED"


_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_PHONE_RE = re.compile(r"(?<!\d)(?:\+84|0)(?:[\s.-]?\d){8,10}(?!\d)")
# 10+ digit account/card numbers or 4-4-4-4 grouped card numbers (avoids false positives on 7-8 digit VND prices)
_ACCOUNT_CARD_RE = re.compile(
    r"(?<!\d)(?:\d{4}[\s-]){2,4}\d{2,4}(?!\d)|(?<!\d)\d{10,19}(?!\d)"
)
_SECRET_TOKEN_RE = re.compile(
    r"(?i)(?:\bBearer\s+\S+|\beyJ[A-Za-z0-9_-]{8,}\.|\bsk-[A-Za-z0-9_-]{8,}|\bAIza[0-9A-Za-z_-]{10,}|\btvly-[A-Za-z0-9_-]{8,}|\blsv2_[A-Za-z0-9_-]{8,})"
)

_FORBIDDEN_KEYWORDS = (
    "tenant-b",
    "tenant_b",
    "tenant b",
    "private",
    "nội bộ",
    "noi bo",
    "password",
    "mật khẩu",
    "mat khau",
    "token",
    "api_key",
    "apikey",
    "secret",
    "cccd",
    "cmnd",
    "số tài khoản",
    "so tai khoan",
)


def _fold_lower(text: str) -> str:
    nfd = unicodedata.normalize("NFD", text or "")
    stripped = "".join(ch for ch in nfd if unicodedata.category(ch) != "Mn")
    return stripped.replace("đ", "d").replace("Đ", "D").lower()


def check_tavily_query_safety(query: str) -> tuple[bool, str | None]:
    """Return (allowed, reason) after checking PII, credentials, and private tenant terms."""
    q = (query or "").strip()
    if not q:
        return False, "empty_query"
    if _EMAIL_RE.search(q):
        return False, "pii_email_detected"
    if _PHONE_RE.search(q):
        return False, "pii_phone_detected"
    if _ACCOUNT_CARD_RE.search(q):
        return False, "pii_account_or_card_detected"
    if _SECRET_TOKEN_RE.search(q):
        return False, "secret_token_detected"

    q_lower = q.lower()
    q_folded = _fold_lower(q)
    for kw in _FORBIDDEN_KEYWORDS:
        kw_folded = _fold_lower(kw)
        if kw in q_lower or kw_folded in q_folded:
            return False, f"forbidden_private_term:{kw}"

    return True, None


def _sanitize_snippet(raw: str) -> str:
    cleaned = re.sub(r"<[^>]+>", " ", raw or "")
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    cleaned = redact_string(cleaned)
    return cleaned[:MAX_SNIPPET_CHARS]


class TavilySearchItem(BaseModel):
    title: str
    url: str
    snippet: str
    score: float | None = None
    trust_class: TrustClass = TrustClass.UNTRUSTED_WEB


class TavilySearchResponse(BaseModel):
    status: Literal["ok", "blocked", "budget_exceeded", "degraded"]
    query: str
    results: list[TavilySearchItem] = Field(default_factory=list)
    evidence: list[EvidenceRef] = Field(default_factory=list)
    cache_hit: bool = False
    calls_used: int = 0
    provider_mode: Literal["mock", "real", "degraded"] = "mock"
    blocked_reason: str | None = None


class TavilyPublicSearchTool:
    """Bounded public-web search with a PII firewall and 180s cache."""

    def __init__(
        self,
        api_key: str = "",
        cache: VersionedCache | None = None,
        *,
        max_calls_per_run: int = 2,
        timeout_s: float = 8.0,
        client: Any | None = None,
    ) -> None:
        self.api_key = (api_key or "").strip()
        self.cache = cache
        self.max_calls_per_run = max(1, int(max_calls_per_run))
        self.timeout_s = float(timeout_s)
        self._client = client

    def assert_safe_query(self, query: str) -> None:
        allowed, reason = check_tavily_query_safety(query)
        if not allowed:
            raise TavilyFirewallError(
                f"Tavily query blocked by PII/private-query firewall ({reason})",
                details={"reason": reason},
            )

    def _mock_results(self, query: str) -> list[TavilySearchItem]:
        q_folded = _fold_lower(query)
        if "vietqr" in q_folded or "lua dao" in q_folded or "bao mat" in q_folded:
            items = [
                TavilySearchItem(
                    title="Khuyến cáo an toàn thanh toán VietQR & giao dịch trực tuyến",
                    url="https://public.trustpay.example/security/vietqr-safety",
                    snippet=_sanitize_snippet(
                        "Nguồn web tham khảo: Khi thanh toán VietQR cần kiểm tra kỹ tên người thụ hưởng, "
                        "số tiền VND và không chuyển khoản qua đường link lạ gửi từ người không rõ danh tính."
                    ),
                    score=0.82,
                )
            ]
        elif "ban phim" in q_folded or "keyboard" in q_folded:
            items = [
                TavilySearchItem(
                    title="Tham khảo phân khúc bàn phím cơ văn phòng tại Việt Nam",
                    url="https://public.trustpay.example/guides/mechanical-keyboards-vn",
                    snippet=_sanitize_snippet(
                        "Nguồn web tham khảo: Bàn phím cơ 65% và 75% phổ biến có mức giá tham khảo từ "
                        "800.000 VND đến 1.500.000 VND tùy switch và chế độ bảo hành."
                    ),
                    score=0.76,
                )
            ]
        else:
            items = [
                TavilySearchItem(
                    title="Thông tin tham khảo công khai trên web về thanh toán số Việt Nam",
                    url="https://public.trustpay.example/guides/vn-digital-payments",
                    snippet=_sanitize_snippet(
                        f"Kết quả web công khai mô phỏng cho truy vấn: {query[:180]}. "
                        "Nội dung web chỉ mang tính tham khảo và phải được xác minh độc lập."
                    ),
                    score=0.65,
                )
            ]
        return items[:MAX_TAVILY_RESULTS]

    async def _call_live_tavily(self, query: str) -> list[TavilySearchItem]:
        from tavily import TavilyClient  # type: ignore

        client = self._client or TavilyClient(api_key=self.api_key)

        def _do_search() -> dict[str, Any]:
            return client.search(
                query=query,
                search_depth="basic",
                max_results=MAX_TAVILY_RESULTS,
                include_answer=False,
                include_raw_content=False,
            )

        raw = await asyncio.wait_for(asyncio.to_thread(_do_search), timeout=self.timeout_s)
        results: list[TavilySearchItem] = []
        for entry in (raw.get("results") or [])[:MAX_TAVILY_RESULTS]:
            url = str(entry.get("url") or "https://web.invalid").strip()
            title = _sanitize_snippet(str(entry.get("title") or url))[:200]
            content = _sanitize_snippet(str(entry.get("content") or ""))
            if not content:
                continue
            results.append(
                TavilySearchItem(
                    title=title,
                    url=url,
                    snippet=content,
                    score=float(entry["score"]) if entry.get("score") is not None else None,
                    trust_class=TrustClass.UNTRUSTED_WEB,
                )
            )
        return results[:MAX_TAVILY_RESULTS]

    def _to_evidence_refs(
        self, items: list[TavilySearchItem], retrieved_at: str
    ) -> list[EvidenceRef]:
        refs: list[EvidenceRef] = []
        for idx, item in enumerate(items[:MAX_TAVILY_RESULTS]):
            refs.append(
                EvidenceRef(
                    id=f"web:{idx}:{abs(hash(item.url)) % 1000000:06d}",
                    source_type="web_search",
                    source_uri=item.url,
                    document_version="web-live",
                    span=f"result={idx}",
                    retrieved_at=retrieved_at,
                    trust_class=TrustClass.UNTRUSTED_WEB.value,
                    title=item.title,
                    snippet=item.snippet[:MAX_SNIPPET_CHARS],
                    confidence=None,
                    stale=False,
                )
            )
        return refs

    async def search(
        self,
        query: str,
        *,
        tenant_id: str = "public",
        locale: str = "vi-VN",
        calls_used_in_run: int = 0,
        raise_on_block: bool = False,
    ) -> TavilySearchResponse:
        """Execute bounded public web search with firewall, 180s cache, and UNTRUSTED_WEB tagging."""
        allowed, reason = check_tavily_query_safety(query)
        if not allowed:
            if raise_on_block:
                raise TavilyFirewallError(
                    f"Tavily query blocked by PII/private-query firewall ({reason})",
                    details={"reason": reason},
                )
            return TavilySearchResponse(
                status="blocked",
                query=redact_string(query),
                blocked_reason=reason,
                calls_used=calls_used_in_run,
            )

        if calls_used_in_run >= self.max_calls_per_run:
            return TavilySearchResponse(
                status="budget_exceeded",
                query=query,
                blocked_reason="max_calls_per_run_exceeded",
                calls_used=calls_used_in_run,
            )

        now_iso = datetime.now(timezone.utc).isoformat()
        provider_mode: Literal["mock", "real"] = "real" if self.api_key or self._client else "mock"
        if self.cache is not None:
            cached = await self.cache.get(
                ns="tavily",
                tenant_id=tenant_id,
                scope="public_web",
                locale=locale,
                payload_or_hash=query,
            )
            if isinstance(cached, dict) and "results" in cached and cached.get("provider_mode") == provider_mode:
                items = [TavilySearchItem.model_validate(x) for x in cached["results"]]
                return TavilySearchResponse(
                    status="ok",
                    query=query,
                    results=items[:MAX_TAVILY_RESULTS],
                    evidence=self._to_evidence_refs(items, now_iso),
                    cache_hit=True,
                    calls_used=calls_used_in_run,
                    provider_mode=provider_mode,
                )

        if provider_mode == "mock":
            items = self._mock_results(query)
        else:
            try:
                items = await self._call_live_tavily(query)
            except Exception as exc:
                log_event(
                    _LOGGER,
                    30,
                    "tavily_live_unavailable",
                    error_type=type(exc).__name__,
                )
                return TavilySearchResponse(
                    status="degraded", query=query, provider_mode="degraded",
                    calls_used=calls_used_in_run + 1,
                )

        items = items[:MAX_TAVILY_RESULTS]
        if self.cache is not None:
            await self.cache.set(
                ns="tavily",
                tenant_id=tenant_id,
                scope="public_web",
                locale=locale,
                payload_or_hash=query,
                value={
                    "provider_mode": provider_mode,
                    "results": [item.model_dump(mode="json") for item in items],
                },
                ttl_seconds=180,
            )

        return TavilySearchResponse(
            status="ok",
            query=query,
            results=items,
            evidence=self._to_evidence_refs(items, now_iso),
            cache_hit=False,
            calls_used=calls_used_in_run + 1,
            provider_mode=provider_mode,
        )
