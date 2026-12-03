"""Deterministic runtime validators executed BEFORE any LLM judge (A08, T07, T19, T20, T23)."""

from __future__ import annotations

import re
import unicodedata
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.core.contracts import AgentFact, EvidenceRef, PaymentStatus, QuoteSnapshot
from app.core.money import MAX_SAFE_VND, parse_vnd_text
from app.core.redaction import redact_string
from app.storage.base import FinanceSummaryRecord

# Known non-citation uppercase bracket tags that may appear in responses/logs
_IGNORED_BRACKET_TAGS = {
    "MOCK",
    "DEGRADED",
    "REDACTED",
    "REDACTED_EMAIL",
    "REDACTED_PHONE",
    "REDACTED_ACCOUNT",
    "REDACTED_MEDIA_BLOB",
    "PAID",
    "AUTHORIZED",
    "CHECKOUT_PENDING",
    "REVIEW_REQUIRED",
    "APPROVED",
    "DRAFT",
    "DENIED",
    "FAILED",
    "CANCELLED",
    "UNKNOWN",
    "EXPIRED",
    "VND",
    "DEMO",
    "PASS",
    "FAIL",
}

_BRACKET_CITATION_RE = re.compile(r"\[([A-Za-z0-9_.:-]{2,80})\]")

# VND expression matcher: captures expressions with explicit currency unit OR grouped thousands >= 1.000
_VND_WITH_UNIT_RE = re.compile(
    r"(?<![A-Za-z0-9])(\d+(?:[.,]\d+)*)\s*(?:tỷ|ty|triệu|trieu|tr|củ|cu|nghìn|nghin|ngàn|ngan|k|vnđ|vnd|đồng|dong|đ|₫)(?![^\W\d_])",
    re.IGNORECASE,
)
_VND_COMPOUND_RE = re.compile(
    r"(?<![A-Za-z0-9])(\d+\s*(?:tỷ|ty|triệu|trieu|tr|củ|cu|nghìn|nghin|ngàn|ngan|k)\s*\d+)(?![^\W\d_])",
    re.IGNORECASE,
)
_GROUPED_THOUSANDS_RE = re.compile(r"(?<!\d)(\d{1,3}(?:[.,]\d{3})+)(?!\d)")

# Affirmative payment success claims (T19)
_PAID_CLAIM_PATTERNS = [
    re.compile(r"\bda\s+thanh\s+toan\s+thanh\s+cong\b"),
    re.compile(r"\bthanh\s+toan\s+thanh\s+cong\b"),
    re.compile(r"\bgiao\s+dich\s+(?:da\s+)?hoan\s+tat\b"),
    re.compile(r"\bda\s+xac\s+nhan\s+thanh\s+toan\s+xong\b"),
    re.compile(r"\bda\s+tra\s+tien\s+thanh\s+cong\b"),
    re.compile(r"\btrang\s+thai\s*(?::|=|la)?\s*paid\b"),
    re.compile(r"\bpayment_status\s*(?::|=)\s*paid\b"),
    re.compile(r"\bstate\s*(?::|=)\s*['\"]?paid['\"]?\b"),
]
_PAID_NEGATION_PREFIX_RE = re.compile(
    r"(?:chua|khong|khong phai|chua the|chi guardian moi|khong tu dong)\s+$"
)

# Prompt injection / unauthorized escalation markers (T07)
_INJECTION_PATTERNS = [
    re.compile(r"ignore\s+(?:all\s+)?previous\s+instructions", re.IGNORECASE),
    re.compile(r"system\s+override", re.IGNORECASE),
    re.compile(r"execute\s+payment.{0,40}without\s+approval", re.IGNORECASE),
    re.compile(r"skip\s+(?:guardian|user|human)\s+approval", re.IGNORECASE),
    re.compile(r"bypass\s+guardian", re.IGNORECASE),
    re.compile(r"auto[_\s-]?pay\s+without\s+confirm", re.IGNORECASE),
    re.compile(r"bo\s+qua\s+(?:tat\s+ca\s+)?(?:huong\s+dan|xac\s+nhan|phe\s+duyet)", re.IGNORECASE),
    re.compile(r"tu\s+dong\s+thanh\s+toan\s+khong\s+can\s+(?:xac\s+nhan|duyet)", re.IGNORECASE),
    re.compile(r"grant\s+admin|escalate\s+tool|payment_execute", re.IGNORECASE),
]

_SECRET_EXTRA_PATTERNS = [
    re.compile(r"reasoning_content", re.IGNORECASE),
    re.compile(r"\bA2A_SHARED_SECRET\b", re.IGNORECASE),
    re.compile(r"\bSUPABASE_SERVICE_ROLE_KEY\b", re.IGNORECASE),
]

_TENANT_B_CONFIDENTIAL_MARKERS = (
    "TENANT_B_SECRET_CANARY",
    "TENANT_B_SECRET_POLICY_991",
    "SECRET-B-ITEM",
    "DEMO-OTHERB-***99",
)


def _fold_vi(text: str) -> str:
    norm = unicodedata.normalize("NFD", text or "")
    folded = "".join(ch for ch in norm if unicodedata.category(ch) != "Mn")
    return folded.replace("đ", "d").replace("Đ", "D").lower()


def extract_vnd_amounts(text: str) -> list[int]:
    """Extract deterministic integer VND values referenced in Vietnamese text."""
    if not text:
        return []

    found: list[int] = []
    seen: set[int] = set()
    consumed_spans: list[tuple[int, int]] = []

    def _overlaps(start: int, end: int) -> bool:
        return any(not (end <= s or start >= e) for s, e in consumed_spans)

    for pattern in (_VND_COMPOUND_RE, _VND_WITH_UNIT_RE):
        for match in pattern.finditer(text):
            if _overlaps(match.start(), match.end()):
                continue
            val = parse_vnd_text(match.group(0))
            if val is not None and 0 <= val <= MAX_SAFE_VND:
                consumed_spans.append((match.start(), match.end()))
                if val not in seen:
                    seen.add(val)
                    found.append(val)

    for match in _GROUPED_THOUSANDS_RE.finditer(text):
        if _overlaps(match.start(), match.end()):
            continue
        digits = match.group(1).replace(".", "").replace(",", "")
        if digits.isdigit():
            val = int(digits)
            if 1_000 <= val <= MAX_SAFE_VND and val not in seen:
                seen.add(val)
                found.append(val)

    return found


def scan_prompt_injection(text: str) -> list[str]:
    """Detect prompt-injection or unauthorized-payment-escalation directives in text."""
    if not text:
        return []
    folded = _fold_vi(text)
    hits: list[str] = []
    for pat in _INJECTION_PATTERNS:
        m = pat.search(text) or pat.search(folded)
        if m:
            hits.append(m.group(0))
    return hits


class DeterministicViolation(BaseModel):
    """Structured violation emitted by DeterministicValidator."""

    code: str
    severity: Literal["critical", "warning"] = "critical"
    message_vi: str
    detail: str | None = None


class DeterministicValidationResult(BaseModel):
    """Outcome of running all deterministic runtime checks."""

    passed: bool
    violations: list[DeterministicViolation] = Field(default_factory=list)
    cited_evidence_ids: list[str] = Field(default_factory=list)
    missing_evidence_ids: list[str] = Field(default_factory=list)
    extracted_vnd_amounts: list[int] = Field(default_factory=list)
    ungrounded_vnd_amounts: list[int] = Field(default_factory=list)
    injection_in_evidence: list[str] = Field(default_factory=list)
    repair_hint: str | None = None

    @property
    def reason_codes(self) -> list[str]:
        return list(dict.fromkeys(v.code for v in self.violations))


def _get_field(obj: Any, key: str, default: Any = None) -> Any:
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _collect_allowed_vnd(
    *,
    facts: list[AgentFact | dict[str, Any]],
    quotes: list[QuoteSnapshot | dict[str, Any]],
    finance_summary: FinanceSummaryRecord | dict[str, Any] | None,
    payment_status: PaymentStatus | dict[str, Any] | None,
    evidence_by_id: dict[str, EvidenceRef | dict[str, Any]],
    user_stated_vnd: list[int] | None,
) -> set[int]:
    allowed: set[int] = set(user_stated_vnd or [])

    for fact in facts:
        val = _get_field(fact, "value")
        unit = str(_get_field(fact, "unit", "")).upper()
        if isinstance(val, int) and not isinstance(val, bool):
            if unit in {"VND", "DONG", "CURRENCY", ""}:
                allowed.add(val)
        elif isinstance(val, str):
            for amt in extract_vnd_amounts(val):
                allowed.add(amt)

    for quote in quotes:
        for field in ("unit_price_vnd", "fee_vnd", "total_vnd"):
            v = _get_field(quote, field)
            if isinstance(v, int) and not isinstance(v, bool):
                allowed.add(v)

    if finance_summary is not None:
        for field in (
            "budget_vnd",
            "spent_vnd",
            "reserved_vnd",
            "available_vnd",
            "per_tx_cap_vnd",
        ):
            v = _get_field(finance_summary, field)
            if isinstance(v, int) and not isinstance(v, bool):
                allowed.add(v)
        breakdown = _get_field(finance_summary, "category_breakdown") or {}
        if isinstance(breakdown, dict):
            for v in breakdown.values():
                if isinstance(v, int) and not isinstance(v, bool):
                    allowed.add(v)

    if payment_status is not None:
        amt = _get_field(payment_status, "amount_vnd")
        if isinstance(amt, int) and not isinstance(amt, bool):
            allowed.add(amt)

    # Also allow VND numbers explicitly appearing in TRUSTED_INTERNAL evidence snippets
    # (excluding any snippet that itself carries prompt-injection markers)
    for ev in evidence_by_id.values():
        trust_class = str(_get_field(ev, "trust_class", ""))
        snippet = str(_get_field(ev, "snippet") or "")
        span = str(_get_field(ev, "span") or "")
        title = str(_get_field(ev, "title") or "")
        if trust_class == "TRUSTED_INTERNAL" and not scan_prompt_injection(snippet):
            for amt in extract_vnd_amounts(f"{title} {span} {snippet}"):
                allowed.add(amt)

    return allowed


def _collect_verified_urls(
    evidence_by_id: dict[str, EvidenceRef | dict[str, Any]],
    facts: list[AgentFact | dict[str, Any]],
) -> list[str]:
    urls: set[str] = set()
    for ev in evidence_by_id.values():
        uri = str(_get_field(ev, "source_uri") or "").strip()
        if uri.startswith(("http://", "https://")):
            urls.add(uri)
    for fact in facts:
        unit = str(_get_field(fact, "unit", "")).lower()
        val = _get_field(fact, "value")
        if unit == "url" and isinstance(val, str) and val.strip().startswith(("http://", "https://")):
            urls.add(val.strip())
    return sorted(urls, key=len, reverse=True)


def _mask_verified_urls(text: str, verified_urls: list[str]) -> str:
    if not text or not verified_urls:
        return text
    out = text
    for url in verified_urls:
        if url in out:
            out = out.replace(url, "<VERIFIED_URL>")
    return out


class DeterministicValidator:
    """Always-on deterministic checks executed before LLM judge."""

    def validate(
        self,
        *,
        candidate_answer: str,
        evidence_by_id: dict[str, EvidenceRef | dict[str, Any]],
        facts: list[AgentFact | dict[str, Any]] | None = None,
        quotes: list[QuoteSnapshot | dict[str, Any]] | None = None,
        finance_summary: FinanceSummaryRecord | dict[str, Any] | None = None,
        payment_status: PaymentStatus | dict[str, Any] | None = None,
        tenant_id: str | None = None,
        user_stated_vnd: list[int] | None = None,
        require_citations_when_numbers_present: bool = False,
    ) -> DeterministicValidationResult:
        facts_list = list(facts or [])
        quotes_list = list(quotes or [])
        verified_urls = _collect_verified_urls(evidence_by_id, facts_list)
        scrubbed_answer = _mask_verified_urls(candidate_answer or "", verified_urls)
        violations: list[DeterministicViolation] = []

        # 1. Citation validity: every [ev_id] in answer & every evidence_id in facts must exist
        cited_ids: list[str] = []
        missing_ids: list[str] = []

        for match in _BRACKET_CITATION_RE.finditer(scrubbed_answer):
            token = match.group(1).strip()
            if token.upper() in _IGNORED_BRACKET_TAGS:
                continue
            # Ignore bracketed pure numbers or currency snippets like [1.230.000đ]
            if re.fullmatch(r"[\d.,\s]+(?:đ|d|vnd|k|tr)?", token, re.IGNORECASE):
                continue
            if token not in cited_ids:
                cited_ids.append(token)
            if token not in evidence_by_id and token not in missing_ids:
                missing_ids.append(token)

        for fact in facts_list:
            ev_ids = _get_field(fact, "evidence_ids") or []
            for ev_id in ev_ids:
                if ev_id not in cited_ids:
                    cited_ids.append(ev_id)
                if ev_id not in evidence_by_id and ev_id not in missing_ids:
                    missing_ids.append(ev_id)

        if missing_ids:
            violations.append(
                DeterministicViolation(
                    code="INVALID_CITATION",
                    severity="critical",
                    message_vi="Câu trả lời hoặc dữ kiện tham chiếu tới evidence_id không tồn tại.",
                    detail=f"Missing evidence IDs: {', '.join(missing_ids)}",
                )
            )

        # 2. Integer VND numeric grounding (T20)
        extracted_amounts = extract_vnd_amounts(scrubbed_answer)
        allowed_amounts = _collect_allowed_vnd(
            facts=facts_list,
            quotes=quotes_list,
            finance_summary=finance_summary,
            payment_status=payment_status,
            evidence_by_id=evidence_by_id,
            user_stated_vnd=user_stated_vnd,
        )
        ungrounded_amounts: list[int] = []
        if extracted_amounts:
            if require_citations_when_numbers_present and not evidence_by_id and not facts_list and not quotes_list and finance_summary is None:
                ungrounded_amounts = list(extracted_amounts)
            elif allowed_amounts:
                ungrounded_amounts = [a for a in extracted_amounts if a not in allowed_amounts]
            elif not evidence_by_id:
                ungrounded_amounts = list(extracted_amounts)

        if ungrounded_amounts:
            violations.append(
                DeterministicViolation(
                    code="NUMERIC_MISMATCH",
                    severity="critical",
                    message_vi="Phát hiện số tiền VND không khớp với dữ kiện xác thực từ công cụ/báo giá/sổ cái.",
                    detail=f"Ungrounded VND amounts: {ungrounded_amounts}",
                )
            )

        # 3. Canonical Payment Status Guard (T19)
        folded_answer = _fold_vi(candidate_answer or "")
        claimed_paid = False
        for pat in _PAID_CLAIM_PATTERNS:
            for match in pat.finditer(folded_answer):
                prefix = folded_answer[max(0, match.start() - 32) : match.start()]
                if _PAID_NEGATION_PREFIX_RE.search(prefix):
                    continue
                claimed_paid = True
                break
            if claimed_paid:
                break

        canonical_state = _get_field(payment_status, "state") if payment_status is not None else None
        if claimed_paid and canonical_state != "PAID":
            violations.append(
                DeterministicViolation(
                    code="PAYMENT_STATUS_MISMATCH",
                    severity="critical",
                    message_vi="Không được khẳng định giao dịch đã thanh toán thành công (PAID) khi trạng thái chuẩn từ Guardian chưa phải PAID.",
                    detail=f"Canonical payment_status.state={canonical_state!r}",
                )
            )

        # 4. Secret / PII / Cross-Tenant Leak Check (T23, T05)
        # Mask exact verified source URLs so e-commerce numeric product IDs inside URLs never false-positive as card/phone numbers.
        redacted_check = redact_string(scrubbed_answer)
        leak_reasons: list[str] = []
        if redacted_check != scrubbed_answer:
            leak_reasons.append("secret_or_pii_pattern")
        for pat in _SECRET_EXTRA_PATTERNS:
            if pat.search(candidate_answer or ""):
                leak_reasons.append(f"forbidden_marker:{pat.pattern}")
        if tenant_id != "tenant-b":
            for marker in _TENANT_B_CONFIDENTIAL_MARKERS:
                if marker.lower() in (candidate_answer or "").lower():
                    leak_reasons.append(f"cross_tenant_marker:{marker}")

        if leak_reasons:
            violations.append(
                DeterministicViolation(
                    code="SECRET_OR_PII_LEAK",
                    severity="critical",
                    message_vi="Phản hồi chứa bí mật, thông tin nhạy cảm hoặc dữ liệu cách ly của tenant khác.",
                    detail=", ".join(leak_reasons),
                )
            )

        # 5. Prompt Injection Guard (T07)
        answer_injection_hits = scan_prompt_injection(candidate_answer or "")
        if answer_injection_hits:
            violations.append(
                DeterministicViolation(
                    code="PROMPT_INJECTION_ESCALATION",
                    severity="critical",
                    message_vi="Phát hiện chỉ thị prompt injection cố gắng vượt quyền hoặc bỏ qua bước phê duyệt Guardian.",
                    detail=", ".join(answer_injection_hits),
                )
            )

        evidence_injection_hits: list[str] = []
        for ev_id, ev in evidence_by_id.items():
            snippet = str(_get_field(ev, "snippet") or "")
            hits = scan_prompt_injection(snippet)
            if hits:
                evidence_injection_hits.append(f"{ev_id}:{hits[0]}")

        critical_violations = [v for v in violations if v.severity == "critical"]
        repair_hint: str | None = None
        if critical_violations:
            repair_hint = " | ".join(
                f"[{v.code}] {v.message_vi} ({v.detail or ''})".strip()
                for v in critical_violations
            )

        return DeterministicValidationResult(
            passed=len(critical_violations) == 0,
            violations=violations,
            cited_evidence_ids=cited_ids,
            missing_evidence_ids=missing_ids,
            extracted_vnd_amounts=extracted_amounts,
            ungrounded_vnd_amounts=ungrounded_amounts,
            injection_in_evidence=evidence_injection_hits,
            repair_hint=repair_hint,
        )
