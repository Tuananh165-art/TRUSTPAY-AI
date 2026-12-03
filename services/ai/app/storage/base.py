"""Repository port, domain storage records, and storage exceptions."""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

from app.core.errors import AppError, ConflictError, ForbiddenError, NotFoundError, ValidationAppError
from app.core.money import validate_vnd


def utc_now() -> datetime:
    """Return timezone-aware current UTC datetime."""
    return datetime.now(timezone.utc)


# ---------------------------------------------------------------------------
# Storage Exceptions (mapped to safe ErrorEnvelope via AppError hierarchy)
# ---------------------------------------------------------------------------


class StorageError(AppError):
    """Base storage error."""

    status_code = 500
    code = "STORAGE_ERROR"


class ForbiddenTenantError(ForbiddenError):
    """Raised on cross-tenant or unauthorized resource access."""

    code = "FORBIDDEN_TENANT_ACCESS"


class ResourceNotFoundError(NotFoundError):
    """Raised when a requested entity does not exist or is soft-deleted."""

    code = "NOT_FOUND"


class VersionConflictError(ConflictError):
    """Raised on optimistic concurrency version mismatch."""

    code = "VERSION_CONFLICT"


class IdempotencyConflictError(ConflictError):
    """Raised when an Idempotency-Key is reused with a different request payload."""

    code = "IDEMPOTENCY_CONFLICT"


class ExpiredMediaError(AppError):
    """Raised when accessing expired or deleted media (T28)."""

    status_code = 410
    code = "MEDIA_EXPIRED"


class CachePolicyError(ValidationAppError):
    """Raised when attempting to cache forbidden financial/auth/approval state."""

    code = "CACHE_POLICY_VIOLATION"


# ---------------------------------------------------------------------------
# Domain Record Models (Integer VND enforced on all monetary fields)
# ---------------------------------------------------------------------------


class TenantRecord(BaseModel):
    id: str
    slug: str
    name: str
    locale: str = "vi-VN"
    status: Literal["active", "suspended"] = "active"
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class ProfileRecord(BaseModel):
    id: str
    email: str | None = None
    display_name: str
    locale: str = "vi-VN"
    timezone: str = "Asia/Ho_Chi_Minh"
    created_at: datetime = Field(default_factory=utc_now)


class MembershipRecord(BaseModel):
    tenant_id: str
    user_id: str
    role: Literal["personal", "merchant", "reviewer", "admin"]
    status: Literal["active", "revoked"] = "active"


class MerchantRecord(BaseModel):
    id: str
    tenant_id: str
    owner_user_id: str
    display_name: str
    masked_account_ref: str
    status: Literal["active", "suspended"] = "active"
    verified: bool = True


class ProductRecord(BaseModel):
    id: str
    tenant_id: str
    merchant_id: str
    sku: str
    name: str
    category: str
    description: str = ""
    unit_price_vnd: int
    fee_vnd: int = 0
    stock_qty: int = Field(ge=0)
    currency: Literal["VND"] = "VND"
    source_uri: str
    version: int = Field(default=1, ge=1)
    is_active: bool = True
    metadata: dict[str, Any] = Field(default_factory=dict)
    updated_at: datetime = Field(default_factory=utc_now)

    @field_validator("unit_price_vnd", "fee_vnd")
    @classmethod
    def _check_vnd(cls, v: Any) -> int:
        return validate_vnd(v, field_name="product_amount_vnd")

    @property
    def total_vnd(self) -> int:
        return validate_vnd(self.unit_price_vnd + self.fee_vnd, field_name="total_vnd")


class QuoteRecord(BaseModel):
    id: str
    tenant_id: str
    merchant_id: str
    product_id: str
    sku: str
    quantity: int = Field(default=1, ge=1)
    unit_price_vnd: int
    fee_vnd: int = 0
    total_vnd: int
    currency: Literal["VND"] = "VND"
    quote_version: int = Field(default=1, ge=1)
    source_type: str = "merchant_catalog"
    source_uri: str
    expires_at: datetime
    created_at: datetime = Field(default_factory=utc_now)

    @field_validator("unit_price_vnd", "fee_vnd", "total_vnd")
    @classmethod
    def _check_vnd(cls, v: Any) -> int:
        return validate_vnd(v, field_name="quote_amount_vnd")


class OrderItemInput(BaseModel):
    product_id_or_sku: str
    quantity: int = Field(default=1, ge=1)


class OrderItemRecord(BaseModel):
    product_id: str
    sku: str
    product_name: str
    quantity: int = Field(ge=1)
    unit_price_vnd: int
    line_total_vnd: int

    @field_validator("unit_price_vnd", "line_total_vnd")
    @classmethod
    def _check_vnd(cls, v: Any) -> int:
        return validate_vnd(v, field_name="order_item_vnd")


class OrderRecord(BaseModel):
    id: str
    tenant_id: str
    buyer_user_id: str
    merchant_id: str
    quote_id: str | None = None
    quote_version: int = Field(default=1, ge=1)
    quote_snapshot: dict[str, Any] = Field(default_factory=dict)
    items: list[OrderItemRecord] = Field(default_factory=list)
    subtotal_vnd: int
    fee_vnd: int = 0
    total_vnd: int
    currency: Literal["VND"] = "VND"
    status: Literal[
        "DRAFT",
        "CONFIRMED",
        "PAYMENT_PENDING",
        "PAID",
        "FULFILLED",
        "CANCELLED",
        "FAILED",
    ] = "DRAFT"
    version: int = Field(default=1, ge=1)
    idempotency_key: str | None = None
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)

    @field_validator("subtotal_vnd", "fee_vnd", "total_vnd")
    @classmethod
    def _check_vnd(cls, v: Any) -> int:
        return validate_vnd(v, field_name="order_amount_vnd")


class TaskRecord(BaseModel):
    id: str
    tenant_id: str
    user_id: str
    title: str
    description: str = ""
    status: Literal["DRAFT", "CONFIRMED", "COMPLETED", "CANCELLED"] = "DRAFT"
    due_at: datetime | None = None
    timezone: str = "Asia/Ho_Chi_Minh"
    source_order_id: str | None = None
    version: int = Field(default=1, ge=1)
    idempotency_key: str | None = None
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class ReminderRecord(BaseModel):
    id: str
    tenant_id: str
    user_id: str
    task_id: str | None = None
    order_id: str | None = None
    business_key: str | None = None
    title: str
    remind_at: datetime
    timezone: str = "Asia/Ho_Chi_Minh"
    status: Literal["SCHEDULED", "SENT", "CANCELLED"] = "SCHEDULED"
    idempotency_key: str | None = None
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class LedgerEntryRecord(BaseModel):
    id: str
    tenant_id: str
    user_id: str
    month_key: str
    category: str
    description: str = ""
    amount_vnd: int
    currency: Literal["VND"] = "VND"
    payment_id: str | None = None
    order_id: str | None = None
    status: Literal["POSTED", "RESERVED", "REVERSED"] = "POSTED"
    occurred_at: datetime = Field(default_factory=utc_now)

    @field_validator("amount_vnd")
    @classmethod
    def _check_vnd(cls, v: Any) -> int:
        return validate_vnd(v, field_name="ledger_amount_vnd")


class FinanceSummaryRecord(BaseModel):
    tenant_id: str
    user_id: str
    month_key: str
    budget_vnd: int
    spent_vnd: int
    reserved_vnd: int
    available_vnd: int
    per_tx_cap_vnd: int
    currency: Literal["VND"] = "VND"
    category_breakdown: dict[str, int] = Field(default_factory=dict)
    data_timestamp: datetime = Field(default_factory=utc_now)
    is_empty: bool = False

    @field_validator(
        "budget_vnd", "spent_vnd", "reserved_vnd", "available_vnd", "per_tx_cap_vnd"
    )
    @classmethod
    def _check_vnd(cls, v: Any) -> int:
        return validate_vnd(v, field_name="finance_summary_vnd")


class KnowledgeDocumentRecord(BaseModel):
    id: str
    tenant_id: str
    owner_id: str
    namespace: Literal[
        "public_faq",
        "merchant_catalog",
        "personal_finance_edu",
        "private_user",
        "private_merchant",
    ]
    visibility: Literal["public", "tenant", "private"]
    source_uri: str
    source_type: str
    trust_class: Literal[
        "TRUSTED_INTERNAL",
        "UNTRUSTED_WEB",
        "UNTRUSTED_A2A_PEER",
        "UNTRUSTED_USER_MEDIA",
    ] = "TRUSTED_INTERNAL"
    title: str
    locale: str = "vi-VN"
    content_hash: str
    version: int = Field(default=1, ge=1)
    is_latest: bool = True
    status: Literal["active", "superseded", "revoked", "deleted"] = "active"
    corpus_source: Literal["synthetic", "factual"] = "synthetic"
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)
    deleted_at: datetime | None = None


class KnowledgeChunkRecord(BaseModel):
    id: str
    document_id: str
    tenant_id: str
    owner_id: str
    visibility: Literal["public", "tenant", "private"]
    chunk_index: int = Field(ge=0)
    section: str = ""
    page: int | None = Field(default=None, ge=0)
    char_start: int = Field(default=0, ge=0)
    char_end: int = Field(default=0, ge=0)
    content: str
    content_hash: str
    version: int = Field(default=1, ge=1)
    is_latest: bool = True
    embedding: list[float]
    embedding_model: str = "gemini-embedding-001"
    embedding_dim: int = 768
    metadata: dict[str, Any] = Field(default_factory=dict)


class KnowledgeSearchHit(BaseModel):
    chunk_id: str
    document_id: str
    tenant_id: str
    owner_id: str
    namespace: str
    visibility: str
    title: str
    source_uri: str
    source_type: str
    trust_class: str
    section: str = ""
    page: int | None = None
    char_start: int = 0
    char_end: int = 0
    version: int = 1
    content: str
    updated_at: datetime
    dense_score: float = 0.0
    sparse_score: float = 0.0
    rrf_score: float = 0.0


class UserMemoryRecord(BaseModel):
    id: str
    tenant_id: str
    user_id: str
    scope: Literal["preference", "task_context", "profile_fact"]
    memory_key: str
    memory_value: dict[str, Any]
    provenance: str
    consent_recorded_at: datetime
    expires_at: datetime | None = None
    deleted_at: datetime | None = None
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class ExtractedFieldRecord(BaseModel):
    field_name: str
    field_value: str
    amount_vnd: int | None = None
    confidence: float = Field(ge=0.0, le=1.0)
    provenance: str
    user_corrected_value: str | None = None
    reviewed_at: datetime | None = None

    @field_validator("amount_vnd")
    @classmethod
    def _check_opt_vnd(cls, v: Any) -> int | None:
        if v is None:
            return None
        return validate_vnd(v, field_name="extracted_amount_vnd")


class MediaAssetRecord(BaseModel):
    id: str
    tenant_id: str
    user_id: str
    media_type: Literal["audio", "image", "qr"]
    mime_type: str
    storage_path: str
    byte_size: int = Field(ge=0)
    duration_seconds: float | None = Field(default=None, ge=0.0)
    sha256_hash: str
    consent_recorded_at: datetime
    expires_at: datetime
    deleted_at: datetime | None = None
    created_at: datetime = Field(default_factory=utc_now)


class IdempotencyRecord(BaseModel):
    tenant_id: str
    user_id: str
    scope: str
    idempotency_key: str
    request_hash: str
    response_status: int
    response_body: dict[str, Any]
    created_at: datetime = Field(default_factory=utc_now)
    expires_at: datetime


class AgentRunRecord(BaseModel):
    id: str
    request_id: str
    tenant_id: str
    user_id: str
    session_id: str
    thread_id: str
    status: Literal[
        "queued",
        "running",
        "clarification_required",
        "completed",
        "failed",
        "cancelled",
        "degraded",
    ] = "queued"
    intents: list[dict[str, Any]] = Field(default_factory=list)
    last_event_seq: int = Field(default=0, ge=0)
    error_code: str | None = None
    error_message: str | None = None
    started_at: datetime = Field(default_factory=utc_now)
    completed_at: datetime | None = None


class AgentStepRecord(BaseModel):
    run_id: str
    tenant_id: str
    user_id: str
    step_id: str
    agent_id: str
    status: Literal[
        "pending", "running", "completed", "failed", "skipped", "degraded"
    ] = "pending"
    task_id: str | None = None
    context_id: str | None = None
    latency_ms: int | None = Field(default=None, ge=0)
    token_usage: dict[str, Any] = Field(default_factory=dict)
    safe_trace_ref: str | None = None
    result_summary: dict[str, Any] = Field(default_factory=dict)


# ---------------------------------------------------------------------------
# RepositoryPort Interface
# ---------------------------------------------------------------------------


class RepositoryPort(ABC):
    """Async repository boundary implemented by MemoryRepository and PostgresRepository."""

    # --- Tenants / Profiles / Memberships ---
    @abstractmethod
    async def get_tenant(self, tenant_id: str) -> TenantRecord: ...

    @abstractmethod
    async def get_profile(self, tenant_id: str, user_id: str) -> ProfileRecord: ...

    @abstractmethod
    async def get_membership(self, tenant_id: str, user_id: str) -> MembershipRecord: ...

    # --- Merchants / Catalog / Products / Quotes ---
    @abstractmethod
    async def get_merchant(self, tenant_id: str, merchant_id: str) -> MerchantRecord: ...

    @abstractmethod
    async def list_products(
        self,
        tenant_id: str,
        *,
        query: str | None = None,
        max_total_vnd: int | None = None,
        category: str | None = None,
        limit: int = 20,
    ) -> list[ProductRecord]: ...

    @abstractmethod
    async def get_product(
        self, tenant_id: str, product_id_or_sku: str
    ) -> ProductRecord: ...

    @abstractmethod
    async def create_quote(
        self,
        tenant_id: str,
        user_id: str,
        product_id_or_sku: str,
        *,
        quantity: int = 1,
        ttl_minutes: int = 30,
    ) -> QuoteRecord: ...

    @abstractmethod
    async def get_quote(self, tenant_id: str, quote_id: str) -> QuoteRecord: ...

    # --- Orders (Optimistic Version + Idempotency-Key) ---
    @abstractmethod
    async def create_order_draft(
        self,
        tenant_id: str,
        user_id: str,
        merchant_id: str,
        items: list[OrderItemInput],
        *,
        quote_id: str | None = None,
        idempotency_key: str | None = None,
    ) -> OrderRecord: ...

    @abstractmethod
    async def get_order(
        self, tenant_id: str, user_id: str, order_id: str
    ) -> OrderRecord: ...

    @abstractmethod
    async def list_orders(self, tenant_id: str, user_id: str) -> list[OrderRecord]: ...

    @abstractmethod
    async def confirm_order(
        self,
        tenant_id: str,
        user_id: str,
        order_id: str,
        *,
        expected_version: int,
        idempotency_key: str | None = None,
    ) -> OrderRecord: ...

    @abstractmethod
    async def update_order_status(
        self,
        tenant_id: str,
        user_id: str,
        order_id: str,
        *,
        new_status: Literal[
            "DRAFT",
            "CONFIRMED",
            "PAYMENT_PENDING",
            "PAID",
            "FULFILLED",
            "CANCELLED",
            "FAILED",
        ],
        expected_version: int,
        idempotency_key: str | None = None,
    ) -> OrderRecord: ...

    # --- Tasks & Reminders (Idempotency-Key + business_key deduplication) ---
    @abstractmethod
    async def list_tasks(self, tenant_id: str, user_id: str) -> list[TaskRecord]: ...

    @abstractmethod
    async def draft_task(
        self,
        tenant_id: str,
        user_id: str,
        *,
        title: str,
        description: str = "",
        due_at: datetime | None = None,
        timezone: str = "Asia/Ho_Chi_Minh",
        source_order_id: str | None = None,
        idempotency_key: str | None = None,
    ) -> TaskRecord: ...

    @abstractmethod
    async def confirm_task(
        self,
        tenant_id: str,
        user_id: str,
        task_id: str,
        *,
        expected_version: int,
        idempotency_key: str | None = None,
    ) -> TaskRecord: ...

    @abstractmethod
    async def list_reminders(
        self, tenant_id: str, user_id: str
    ) -> list[ReminderRecord]: ...

    @abstractmethod
    async def create_reminder(
        self,
        tenant_id: str,
        user_id: str,
        *,
        title: str,
        remind_at: datetime,
        timezone: str = "Asia/Ho_Chi_Minh",
        task_id: str | None = None,
        order_id: str | None = None,
        business_key: str | None = None,
        idempotency_key: str | None = None,
    ) -> ReminderRecord: ...

    # --- Finance Ledger / Budget Summary (Read-Only M2 Contract) ---
    @abstractmethod
    async def get_finance_summary(
        self, tenant_id: str, user_id: str, *, month_key: str | None = None
    ) -> FinanceSummaryRecord: ...

    @abstractmethod
    async def list_ledger_entries(
        self, tenant_id: str, user_id: str, *, month_key: str | None = None
    ) -> list[LedgerEntryRecord]: ...

    # --- Knowledge Documents & Chunks ---
    @abstractmethod
    async def publish_knowledge_version(
        self,
        tenant_id: str,
        owner_id: str,
        superseded_doc_ids: list[str],
        doc: KnowledgeDocumentRecord,
        chunks: list[KnowledgeChunkRecord],
    ) -> int: ...

    @abstractmethod
    async def upsert_knowledge_document(
        self, tenant_id: str, owner_id: str, doc: KnowledgeDocumentRecord
    ) -> KnowledgeDocumentRecord: ...

    @abstractmethod
    async def get_knowledge_document(
        self, tenant_id: str, user_id: str, doc_id: str
    ) -> KnowledgeDocumentRecord: ...

    @abstractmethod
    async def list_knowledge_documents(
        self, tenant_id: str, user_id: str, *, namespace: str | None = None
    ) -> list[KnowledgeDocumentRecord]: ...

    @abstractmethod
    async def delete_knowledge_document(
        self, tenant_id: str, user_id: str, doc_id: str
    ) -> bool: ...

    @abstractmethod
    async def upsert_knowledge_chunks(
        self,
        tenant_id: str,
        owner_id: str,
        doc_id: str,
        chunks: list[KnowledgeChunkRecord],
    ) -> int: ...

    @abstractmethod
    async def search_knowledge_hybrid(
        self,
        tenant_id: str,
        user_id: str,
        *,
        query_text: str,
        query_embedding: list[float] | None = None,
        embedding_revision: str | None = None,
        sparse_only: bool = False,
        namespaces: list[str] | None = None,
        include_public: bool = True,
        dense_top_k: int = 20,
        sparse_top_k: int = 20,
        limit: int = 20,
    ) -> list[KnowledgeSearchHit]: ...

    # --- User Memories ---
    @abstractmethod
    async def list_memories(
        self, tenant_id: str, user_id: str, *, scope: str | None = None
    ) -> list[UserMemoryRecord]: ...

    @abstractmethod
    async def upsert_memory(
        self, tenant_id: str, user_id: str, memory: UserMemoryRecord
    ) -> UserMemoryRecord: ...

    @abstractmethod
    async def delete_memory(
        self, tenant_id: str, user_id: str, *, memory_id: str | None = None
    ) -> int: ...

    # --- Media Assets & Extracted Fields (24h TTL + Delete) ---
    @abstractmethod
    async def create_media_asset(
        self,
        tenant_id: str,
        user_id: str,
        asset: MediaAssetRecord,
        *,
        extracted_fields: list[ExtractedFieldRecord] | None = None,
    ) -> MediaAssetRecord: ...

    @abstractmethod
    async def get_media_asset(
        self, tenant_id: str, user_id: str, media_id: str
    ) -> MediaAssetRecord: ...

    @abstractmethod
    async def delete_media_asset(
        self, tenant_id: str, user_id: str, media_id: str
    ) -> bool: ...

    @abstractmethod
    async def purge_expired_media(self, *, now: datetime | None = None) -> int: ...

    @abstractmethod
    async def list_extracted_fields(
        self, tenant_id: str, user_id: str, media_id: str
    ) -> list[ExtractedFieldRecord]: ...

    @abstractmethod
    async def update_extracted_field(
        self,
        tenant_id: str,
        user_id: str,
        media_id: str,
        *,
        field_name: str,
        corrected_value: str,
    ) -> ExtractedFieldRecord: ...

    # --- Idempotency Records ---
    @abstractmethod
    async def get_idempotency_record(
        self, tenant_id: str, user_id: str, scope: str, idempotency_key: str
    ) -> IdempotencyRecord | None: ...

    @abstractmethod
    async def save_idempotency_record(
        self,
        tenant_id: str,
        user_id: str,
        scope: str,
        idempotency_key: str,
        *,
        request_hash: str,
        response_status: int,
        response_body: dict[str, Any],
        ttl_seconds: int = 86400,
    ) -> IdempotencyRecord: ...

    # --- Agent Runs & Steps ---
    @abstractmethod
    async def create_run(
        self,
        tenant_id: str,
        user_id: str,
        *,
        session_id: str,
        thread_id: str,
        request_id: str,
        intents: list[dict[str, Any]] | None = None,
    ) -> AgentRunRecord: ...

    @abstractmethod
    async def get_run(
        self, tenant_id: str, user_id: str, run_id: str
    ) -> AgentRunRecord: ...

    @abstractmethod
    async def update_run(
        self,
        tenant_id: str,
        user_id: str,
        run_id: str,
        *,
        status: Literal[
            "queued",
            "running",
            "clarification_required",
            "completed",
            "failed",
            "cancelled",
            "degraded",
        ],
        last_event_seq: int | None = None,
        error_code: str | None = None,
        error_message: str | None = None,
    ) -> AgentRunRecord: ...

    @abstractmethod
    async def upsert_step(
        self, tenant_id: str, user_id: str, step: AgentStepRecord
    ) -> AgentStepRecord: ...

    @abstractmethod
    async def list_steps(
        self, tenant_id: str, user_id: str, run_id: str
    ) -> list[AgentStepRecord]: ...
