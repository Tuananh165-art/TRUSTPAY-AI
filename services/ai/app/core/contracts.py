"""Pydantic v2 contract models matching packages/contracts/schemas/*.schema.json."""

from __future__ import annotations

import hashlib
import json
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

import jsonschema
from pydantic import BaseModel, ConfigDict, Field, field_validator
from referencing import Registry, Resource

from app.core.money import validate_vnd

_REPO_ROOT = Path(__file__).resolve().parents[4]
_SCHEMAS_DIR = _REPO_ROOT / "packages" / "contracts" / "schemas"


class ContractModel(BaseModel):
    """Base contract model forbidding unknown properties to match schema additionalProperties:false."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class RequestContext(ContractModel):
    request_id: str = Field(min_length=1)
    user_id: str = Field(min_length=1)
    tenant_id: str = Field(min_length=1)
    session_id: str = Field(min_length=1)
    thread_id: str | None = None
    role: Literal["personal", "merchant", "reviewer", "service"]
    locale: str = Field(default="vi-VN", min_length=2)
    timezone: str = Field(default="Asia/Ho_Chi_Minh", min_length=1)
    auth_source: Literal["supabase_jwt", "demo_session", "service_token"] = "demo_session"
    issued_at: str | None = None


class EvidenceRef(ContractModel):
    id: str = Field(min_length=1)
    source_type: Literal[
        "knowledge_chunk",
        "catalog_product",
        "a2a_quote",
        "ledger_entry",
        "order_record",
        "task_record",
        "web_search",
        "media_ocr",
        "media_stt",
        "media_qr",
        "policy_rule",
    ]
    source_uri: str = Field(min_length=1)
    document_version: str = Field(min_length=1)
    span: str = Field(min_length=1)
    retrieved_at: str
    trust_class: Literal[
        "TRUSTED_INTERNAL",
        "UNTRUSTED_WEB",
        "UNTRUSTED_A2A_PEER",
        "UNTRUSTED_USER_MEDIA",
    ]
    title: str | None = None
    snippet: str | None = None
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    stale: bool = False


class ErrorEnvelope(ContractModel):
    code: str = Field(min_length=1)
    message: str = Field(min_length=1)
    request_id: str = Field(min_length=1)
    details: dict[str, Any] | list[Any] | None = None


class AgentFact(ContractModel):
    key: str = Field(min_length=1)
    value: str | int | float | bool
    unit: str
    evidence_ids: list[str]


class AgentProposalRef(ContractModel):
    type: Literal["order_draft", "task_draft", "payment_proposal", "memory_preference"]
    resource_ref: str = Field(min_length=1)
    version: int = Field(ge=1)
    requires_confirmation: bool


class AgentMetrics(ContractModel):
    latency_ms: int = Field(ge=0)
    tool_calls: int = Field(ge=0)
    model_id: str | None = None
    token_count: int | None = Field(default=None, ge=0)
    fallback_used: bool = False


class AgentResult(ContractModel):
    request_id: str = Field(min_length=1)
    step_id: str = Field(min_length=1)
    agent_id: Literal[
        "shopping",
        "personal",
        "sales",
        "finance",
        "payment",
        "orchestrator",
        "evaluator",
    ]
    status: Literal["completed", "clarify_required", "degraded", "failed", "abstained"]
    summary: str
    facts: list[AgentFact]
    evidence: list[EvidenceRef]
    proposals: list[AgentProposalRef]
    missing_fields: list[str]
    warnings: list[str]
    errors: list[ErrorEnvelope]
    metrics: AgentMetrics


class QuoteSnapshot(ContractModel):
    quote_id: str = Field(min_length=1)
    quote_version: int = Field(ge=1)
    tenant_id: str = Field(min_length=1)
    merchant_ref: str = Field(min_length=1)
    merchant_display_name: str = Field(min_length=1)
    merchant_masked_id: str = Field(min_length=1)
    sku: str = Field(min_length=1)
    product_name: str = Field(min_length=1)
    quantity: int = Field(ge=1)
    unit_price_vnd: int
    fee_vnd: int
    total_vnd: int
    currency: Literal["VND"] = "VND"
    stock_available: int = Field(ge=0)
    expires_at: str
    source_evidence_id: str = Field(min_length=1)
    a2a_task_id: str | None = None
    quote_hash: str = Field(min_length=1)

    @field_validator("unit_price_vnd", "fee_vnd", "total_vnd", mode="before")
    @classmethod
    def _check_vnd(cls, v: Any) -> int:
        return validate_vnd(v)


class ProposalItem(ContractModel):
    sku: str = Field(min_length=1)
    name: str = Field(min_length=1)
    quantity: int = Field(ge=1)
    unit_price_vnd: int
    line_total_vnd: int

    @field_validator("unit_price_vnd", "line_total_vnd", mode="before")
    @classmethod
    def _check_vnd(cls, v: Any) -> int:
        return validate_vnd(v)


class PaymentProposal(ContractModel):
    proposal_id: str = Field(min_length=1)
    version: int = Field(ge=1)
    request_id: str = Field(min_length=1)
    user_ref: str = Field(min_length=1)
    tenant_ref: str = Field(min_length=1)
    agent_ref: str = Field(min_length=1)
    order_ref: str = Field(min_length=1)
    merchant_ref: str = Field(min_length=1)
    merchant_masked_id: str | None = None
    quote_ref: str = Field(min_length=1)
    quote_version: int = Field(ge=1)
    items: list[ProposalItem] = Field(min_length=1)
    subtotal_vnd: int
    fee_vnd: int
    total_vnd: int
    currency: Literal["VND"] = "VND"
    state: Literal[
        "DRAFT",
        "PROPOSED",
        "REVIEW_REQUIRED",
        "APPROVED",
        "AUTHORIZED",
        "CHECKOUT_PENDING",
        "PAID",
        "FAILED",
        "CANCELLED",
        "UNKNOWN",
        "DENIED",
        "EXPIRED",
    ]
    expires_at: str
    canonical_terms_hash: str = Field(min_length=1)
    source_evidence_ids: list[str]
    created_at: str

    @field_validator("subtotal_vnd", "fee_vnd", "total_vnd", mode="before")
    @classmethod
    def _check_vnd(cls, v: Any) -> int:
        return validate_vnd(v)


class ApprovalRecord(ContractModel):
    approval_id: str = Field(min_length=1)
    proposal_id: str = Field(min_length=1)
    expected_version: int = Field(ge=1)
    canonical_terms_hash: str = Field(min_length=1)
    user_ref: str = Field(min_length=1)
    tenant_ref: str = Field(min_length=1)
    action: Literal["APPROVE", "REJECT"]
    nonce: str = Field(min_length=1)
    idempotency_key: str = Field(min_length=1)
    ui_session_ref: str | None = None
    reason: str | None = None
    decided_at: str


class BudgetSnapshot(ContractModel):
    budget_vnd: int
    spent_vnd: int
    reserved_vnd: int
    available_vnd: int
    per_tx_cap_vnd: int

    @field_validator(
        "budget_vnd",
        "spent_vnd",
        "reserved_vnd",
        "available_vnd",
        "per_tx_cap_vnd",
        mode="before",
    )
    @classmethod
    def _check_vnd(cls, v: Any) -> int:
        return validate_vnd(v)


class GuardianDecision(ContractModel):
    proposal_id: str = Field(min_length=1)
    version: int = Field(ge=1)
    decision: Literal["ALLOW_TO_INITIATE_CHECKOUT", "REQUIRE_REVIEW", "DENY"]
    reason_codes: list[str]
    policy_version: str = Field(min_length=1)
    required_actions: list[str]
    evidence_refs: list[EvidenceRef]
    decision_at: str
    reason_summary_vi: str = Field(min_length=1)
    provider_calls_made: int = Field(default=0, ge=0)
    budget_snapshot: BudgetSnapshot | None = None


class PaymentStatus(ContractModel):
    payment_id: str = Field(min_length=1)
    proposal_id: str | None = None
    order_ref: str = Field(min_length=1)
    state: Literal[
        "AUTHORIZED",
        "CHECKOUT_PENDING",
        "PAID",
        "FAILED",
        "CANCELLED",
        "UNKNOWN",
        "DENIED",
        "EXPIRED",
    ]
    provider_mode: Literal["mock", "sepay_sandbox"]
    amount_vnd: int
    currency: Literal["VND"] = "VND"
    updated_at: str
    receipt_ref: str | None = None
    reason_code: str | None = None
    provider_calls_count: int = Field(default=0, ge=0)
    reconciled_at: str | None = None

    @field_validator("amount_vnd", mode="before")
    @classmethod
    def _check_vnd(cls, v: Any) -> int:
        return validate_vnd(v)


class SSEEvent(ContractModel):
    event_id: str = Field(min_length=1)
    cursor: int = Field(ge=1)
    run_id: str = Field(min_length=1)
    event_type: Literal[
        "run.started",
        "agent.started",
        "agent.completed",
        "evidence.ready",
        "clarification.required",
        "proposal.ready",
        "approval.required",
        "payment.pending",
        "payment.paid",
        "payment.denied",
        "payment.unknown",
        "evaluation.completed",
        "run.completed",
        "run.failed",
    ]
    timestamp: str
    agent_id: Literal[
        "shopping",
        "personal",
        "sales",
        "finance",
        "payment",
        "orchestrator",
        "evaluator",
    ] | None = None
    step_id: str | None = None
    payload: dict[str, Any]


def compute_canonical_terms_hash(
    *,
    proposal_id: str,
    version: int,
    user_ref: str,
    tenant_ref: str,
    order_ref: str,
    merchant_ref: str,
    quote_ref: str,
    quote_version: int,
    items: list[ProposalItem] | list[dict[str, Any]],
    subtotal_vnd: int,
    fee_vnd: int,
    total_vnd: int,
    currency: str = "VND",
    expires_at: str,
) -> str:
    """Compute canonical SHA-256 hash over immutable payment proposal terms."""
    normalized_items = [
        item.model_dump(mode="json") if isinstance(item, ProposalItem) else dict(item)
        for item in items
    ]
    canonical_obj = {
        "proposal_id": proposal_id,
        "version": version,
        "user_ref": user_ref,
        "tenant_ref": tenant_ref,
        "order_ref": order_ref,
        "merchant_ref": merchant_ref,
        "quote_ref": quote_ref,
        "quote_version": quote_version,
        "items": [
            {
                "sku": str(it["sku"]),
                "name": str(it["name"]),
                "quantity": int(it["quantity"]),
                "unit_price_vnd": validate_vnd(it["unit_price_vnd"]),
                "line_total_vnd": validate_vnd(it["line_total_vnd"]),
            }
            for it in normalized_items
        ],
        "subtotal_vnd": validate_vnd(subtotal_vnd),
        "fee_vnd": validate_vnd(fee_vnd),
        "total_vnd": validate_vnd(total_vnd),
        "currency": currency,
        "expires_at": expires_at,
    }
    encoded = json.dumps(
        canonical_obj,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")
    digest = hashlib.sha256(encoded).hexdigest()
    return f"sha256:{digest}"


@lru_cache(maxsize=1)
def _schema_registry() -> tuple[Registry[Any], dict[str, dict[str, Any]]]:
    registry: Registry[Any] = Registry()
    schemas: dict[str, dict[str, Any]] = {}
    if not _SCHEMAS_DIR.exists():
        return registry, schemas
    for path in sorted(_SCHEMAS_DIR.glob("*.schema.json")):
        schema = json.loads(path.read_text(encoding="utf-8"))
        name = path.name.removesuffix(".schema.json")
        schemas[name] = schema
        resource = Resource.from_contents(schema)
        if "$id" in schema:
            registry = registry.with_resource(schema["$id"], resource)
        registry = registry.with_resource(path.name, resource)
    return registry, schemas


def validate_against_schema(payload: dict[str, Any] | BaseModel, schema_name: str) -> None:
    """Validate a dict or Pydantic model against packages/contracts/schemas/<schema_name>.schema.json."""
    registry, schemas = _schema_registry()
    if schema_name not in schemas:
        raise FileNotFoundError(
            f"Contract schema '{schema_name}' not found in {_SCHEMAS_DIR}"
        )
    data = (
        payload.model_dump(mode="json")
        if isinstance(payload, BaseModel)
        else payload
    )
    validator = jsonschema.Draft202012Validator(
        schemas[schema_name],
        registry=registry,
        format_checker=jsonschema.FormatChecker(),
    )
    validator.validate(data)
