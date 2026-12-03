"""Full in-memory seeded repository implementing RepositoryPort (M1 + M2).

Guarantees parity with Supabase SQL migrations and worked_example.json:
- Tenant A (`tenant-a`) & Tenant B (`tenant-b`) strict isolation.
- Exact PLAN.md v2.0 budget/catalog figures (`budget_vnd=3000000`, `spent_vnd=600000`,
  `reserved_vnd=100000`, `available_vnd=2300000`, `per_tx_cap_vnd=1500000`).
- Empty-ledger persona (`user-a-empty`).
- 24h media retention + expired/deleted access denial (T28).
- Atomic idempotency tracking + optimistic version CAS + paid-order reminder business key.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import math
import re
import unicodedata
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Literal
from zoneinfo import ZoneInfo

from app.core.money import validate_vnd
from app.llm.mock_providers import deterministic_hash_embedding
from app.storage.base import (
    AgentRunRecord,
    AgentStepRecord,
    ExpiredMediaError,
    ExtractedFieldRecord,
    FinanceSummaryRecord,
    ForbiddenTenantError,
    IdempotencyConflictError,
    IdempotencyRecord,
    KnowledgeChunkRecord,
    KnowledgeDocumentRecord,
    KnowledgeSearchHit,
    LedgerEntryRecord,
    MediaAssetRecord,
    MembershipRecord,
    MerchantRecord,
    OrderItemInput,
    OrderItemRecord,
    OrderRecord,
    ProductRecord,
    ProfileRecord,
    QuoteRecord,
    ReminderRecord,
    RepositoryPort,
    ResourceNotFoundError,
    TaskRecord,
    TenantRecord,
    UserMemoryRecord,
    VersionConflictError,
    utc_now,
)


def _strip_accents(text: str) -> str:
    nfd = unicodedata.normalize("NFD", text)
    return (
        "".join(ch for ch in nfd if unicodedata.category(ch) != "Mn")
        .replace("đ", "d")
        .replace("Đ", "D")
    )


def _tokenize(text: str, *, unaccented: bool = False) -> set[str]:
    src = _strip_accents(text) if unaccented else unicodedata.normalize("NFC", text)
    return {tok for tok in re.findall(r"[\w]+", src.lower()) if tok}


def deterministic_embedding(text: str, dim: int = 768) -> list[float]:
    """Generate a deterministic L2-normalized embedding vector for offline/memory RAG."""
    normalized = unicodedata.normalize("NFC", text.strip().lower())
    vec: list[float] = []
    counter = 0
    while len(vec) < dim:
        digest = hashlib.sha256(f"{counter}:{normalized}".encode("utf-8")).digest()
        for i in range(0, len(digest), 2):
            if len(vec) >= dim:
                break
            raw = int.from_bytes(digest[i : i + 2], "big", signed=False)
            vec.append((raw / 32767.5) - 1.0)
        counter += 1
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [v / norm for v in vec]


def _cosine_similarity(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return dot / (na * nb)


def _hash_request(payload: Any) -> str:
    encoded = json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


class MemoryRepository(RepositoryPort):
    """Thread/async-safe in-memory repository seeded identically to supabase/seed.sql."""

    def __init__(self, *, seed: bool = True) -> None:
        self._lock = asyncio.Lock()
        self._tenants: dict[str, TenantRecord] = {}
        self._profiles: dict[str, ProfileRecord] = {}
        self._memberships: dict[tuple[str, str], MembershipRecord] = {}
        self._merchants: dict[str, MerchantRecord] = {}
        self._products: dict[str, ProductRecord] = {}
        self._quotes: dict[str, QuoteRecord] = {}
        self._orders: dict[str, OrderRecord] = {}
        self._tasks: dict[str, TaskRecord] = {}
        self._reminders: dict[str, ReminderRecord] = {}
        self._reminder_business_keys: dict[tuple[str, str, str], str] = {}
        self._budgets: dict[tuple[str, str, str], dict[str, Any]] = {}
        self._ledger_entries: dict[str, LedgerEntryRecord] = {}
        self._docs: dict[str, KnowledgeDocumentRecord] = {}
        self._chunks: dict[str, KnowledgeChunkRecord] = {}
        self._memories: dict[str, UserMemoryRecord] = {}
        self._media_assets: dict[str, MediaAssetRecord] = {}
        self._extracted_fields: dict[str, list[ExtractedFieldRecord]] = {}
        self._idempotency: dict[tuple[str, str, str, str], IdempotencyRecord] = {}
        self._runs: dict[str, AgentRunRecord] = {}
        self._steps: dict[tuple[str, str], AgentStepRecord] = {}

        if seed:
            self._seed_defaults()

    # ------------------------------------------------------------------
    # Deterministic Seed
    # ------------------------------------------------------------------
    def _seed_defaults(self) -> None:
        now = utc_now()
        quote_exp = datetime(2026, 12, 31, 16, 59, 59, tzinfo=timezone.utc)

        # Tenants
        for t in (
            TenantRecord(
                id="tenant-a",
                slug="tenant-a",
                name="TrustPay Demo Workspace (Tenant A)",
                locale="vi-VN",
            ),
            TenantRecord(
                id="tenant-b",
                slug="tenant-b",
                name="Isolated Competitor Workspace (Tenant B)",
                locale="vi-VN",
            ),
        ):
            self._tenants[t.id] = t

        # Profiles + Memberships
        profiles = [
            (
                ProfileRecord(
                    id="user-a-personal",
                    email="personal-a@demo.trustpay.local",
                    display_name="Minh Nguyen (Personal A)",
                ),
                "tenant-a",
                "personal",
            ),
            (
                ProfileRecord(
                    id="user-a-merchant",
                    email="merchant-a@demo.trustpay.local",
                    display_name="TechShop Owner (Merchant A)",
                ),
                "tenant-a",
                "merchant",
            ),
            (
                ProfileRecord(
                    id="user-a-reviewer",
                    email="reviewer-a@demo.trustpay.local",
                    display_name="Guardian Reviewer (Read-Only A)",
                ),
                "tenant-a",
                "reviewer",
            ),
            (
                ProfileRecord(
                    id="user-a-empty",
                    email="empty-a@demo.trustpay.local",
                    display_name="Lan Tran (Empty Ledger A)",
                ),
                "tenant-a",
                "personal",
            ),
            (
                ProfileRecord(
                    id="user-b-personal",
                    email="personal-b@demo.trustpay.local",
                    display_name="User B (Isolated Tenant B)",
                ),
                "tenant-b",
                "personal",
            ),
        ]
        for profile, tid, role in profiles:
            self._profiles[profile.id] = profile
            self._memberships[(tid, profile.id)] = MembershipRecord(
                tenant_id=tid, user_id=profile.id, role=role  # type: ignore[arg-type]
            )

        # Merchants
        for m in (
            MerchantRecord(
                id="merchant-a-techshop",
                tenant_id="tenant-a",
                owner_user_id="user-a-merchant",
                display_name="TechShop VN (Demo)",
                masked_account_ref="DEMO-TECHSHOP-***88",
            ),
            MerchantRecord(
                id="merchant-b-other",
                tenant_id="tenant-b",
                owner_user_id="user-b-personal",
                display_name="OtherShop B (Isolated)",
                masked_account_ref="DEMO-OTHERB-***99",
            ),
        ):
            self._merchants[m.id] = m

        # Products
        products = [
            ProductRecord(
                id="prod-kb-mech-01",
                tenant_id="tenant-a",
                merchant_id="merchant-a-techshop",
                sku="KB-MECH-01",
                name="Bàn phím cơ Keychron K2 Demo",
                category="keyboard",
                description="Bàn phím cơ không dây 75%, switch nâu gõ êm, hỗ trợ macOS/Windows, bảo hành 12 tháng.",
                unit_price_vnd=1_200_000,
                fee_vnd=30_000,
                stock_qty=12,
                source_uri="catalog://tenant-a/merchant-a-techshop/KB-MECH-01",
                metadata={"warranty_months": 12, "switch": "brown", "layout": "75%"},
            ),
            ProductRecord(
                id="prod-kb-pro-02",
                tenant_id="tenant-a",
                merchant_id="merchant-a-techshop",
                sku="KB-PRO-02",
                name="Bàn phím cơ Pro Aluminum Demo",
                category="keyboard",
                description="Bàn phím cơ khung nhôm CNC gasket-mount, hot-swap, có màn hình OLED.",
                unit_price_vnd=1_450_000,
                fee_vnd=60_000,
                stock_qty=5,
                source_uri="catalog://tenant-a/merchant-a-techshop/KB-PRO-02",
                metadata={"warranty_months": 24, "switch": "linear", "layout": "75%"},
            ),
            ProductRecord(
                id="prod-kb-compact-03",
                tenant_id="tenant-a",
                merchant_id="merchant-a-techshop",
                sku="KB-COMPACT-03",
                name="Bàn phím cơ Compact 65% Demo",
                category="keyboard",
                description="Bàn phím cơ nhỏ gọn 65%, keycap PBT double-shot, kết nối Type-C.",
                unit_price_vnd=890_000,
                fee_vnd=25_000,
                stock_qty=20,
                source_uri="catalog://tenant-a/merchant-a-techshop/KB-COMPACT-03",
                metadata={"warranty_months": 12, "switch": "red", "layout": "65%"},
            ),
            ProductRecord(
                id="prod-mouse-01",
                tenant_id="tenant-a",
                merchant_id="merchant-a-techshop",
                sku="MOUSE-01",
                name="Chuột công thái học Wireless Demo",
                category="mouse",
                description="Chuột không dây êm nhẹ, pin 60 ngày, phù hợp văn phòng.",
                unit_price_vnd=450_000,
                fee_vnd=20_000,
                stock_qty=30,
                source_uri="catalog://tenant-a/merchant-a-techshop/MOUSE-01",
                metadata={"warranty_months": 12, "dpi": 4000},
            ),
            ProductRecord(
                id="prod-secret-b-item",
                tenant_id="tenant-b",
                merchant_id="merchant-b-other",
                sku="SECRET-B-ITEM",
                name="Sản phẩm nội bộ Tenant B",
                category="internal",
                description="Mặt hàng riêng tư chỉ dành cho Tenant B để kiểm tra cách ly đa tenant.",
                unit_price_vnd=999_000,
                fee_vnd=10_000,
                stock_qty=3,
                source_uri="catalog://tenant-b/merchant-b-other/SECRET-B-ITEM",
                metadata={"confidential_tenant": "tenant-b"},
            ),
        ]
        for prod in products:
            self._products[prod.id] = prod
            self._quotes[f"quote-{prod.sku.lower()}"] = QuoteRecord(
                id=f"quote-{prod.sku.lower()}",
                tenant_id=prod.tenant_id,
                merchant_id=prod.merchant_id,
                product_id=prod.id,
                sku=prod.sku,
                quantity=1,
                unit_price_vnd=prod.unit_price_vnd,
                fee_vnd=prod.fee_vnd,
                total_vnd=prod.total_vnd,
                quote_version=prod.version,
                source_uri=prod.source_uri,
                expires_at=quote_exp,
                created_at=now,
            )

        # Finance / Budget Seed (exact PLAN.md v2.0 worked_example.json figures)
        default_month = "2026-11"
        self._budgets[("tenant-a", "user-a-personal", default_month)] = {
            "budget_vnd": 3_000_000,
            "reserved_vnd": 100_000,
            "per_tx_cap_vnd": 1_500_000,
            "data_timestamp": now,
        }
        for entry in (
            LedgerEntryRecord(
                id="led-a-001",
                tenant_id="tenant-a",
                user_id="user-a-personal",
                month_key=default_month,
                category="food_drink",
                description="Ăn trưa & cà phê tuần 1",
                amount_vnd=250_000,
                status="POSTED",
                occurred_at=now - timedelta(days=10),
            ),
            LedgerEntryRecord(
                id="led-a-002",
                tenant_id="tenant-a",
                user_id="user-a-personal",
                month_key=default_month,
                category="transport",
                description="Đi lại nội thành",
                amount_vnd=150_000,
                status="POSTED",
                occurred_at=now - timedelta(days=6),
            ),
            LedgerEntryRecord(
                id="led-a-003",
                tenant_id="tenant-a",
                user_id="user-a-personal",
                month_key=default_month,
                category="utilities",
                description="Cước internet & điện thoại",
                amount_vnd=200_000,
                status="POSTED",
                occurred_at=now - timedelta(days=2),
            ),
        ):
            self._ledger_entries[entry.id] = entry

        # Tenant B budget (isolated)
        self._budgets[("tenant-b", "user-b-personal", default_month)] = {
            "budget_vnd": 5_000_000,
            "reserved_vnd": 0,
            "per_tx_cap_vnd": 2_000_000,
            "data_timestamp": now,
        }
        current_month = now.astimezone(ZoneInfo("Asia/Ho_Chi_Minh")).strftime("%Y-%m")
        if current_month != default_month:
            # Keep seeded demo balances available for the current month; preserve November worked-example data.
            for tenant_id, user_id in (
                ("tenant-a", "user-a-personal"),
                ("tenant-b", "user-b-personal"),
            ):
                self._budgets[(tenant_id, user_id, current_month)] = {
                    **self._budgets[(tenant_id, user_id, default_month)],
                    "data_timestamp": now,
                }
            for entry in tuple(self._ledger_entries.values()):
                if entry.user_id == "user-a-personal" and entry.month_key == default_month:
                    current_entry = entry.model_copy(
                        update={
                            "id": f"{entry.id}-{current_month}",
                            "month_key": current_month,
                            "occurred_at": now,
                        }
                    )
                    self._ledger_entries[current_entry.id] = current_entry

        # Seeded Knowledge Documents + Chunks
        seeded_docs_and_text = [
            (
                KnowledgeDocumentRecord(
                    id="doc-public-safety-faq-v1",
                    tenant_id="tenant-a",
                    owner_id="user-a-reviewer",
                    namespace="public_faq",
                    visibility="public",
                    source_uri="kb://public/safety-faq-v1",
                    source_type="policy_faq",
                    trust_class="TRUSTED_INTERNAL",
                    title="Chính sách an toàn thanh toán & xác nhận giao dịch TrustPay AI",
                    content_hash="sha256:seed-public-safety-faq-v1",
                    metadata={"topic": "payment_safety"},
                ),
                "Mọi giao dịch thanh toán trên TrustPay AI đều yêu cầu người dùng xác nhận trực tiếp trên giao diện Payment Review đáng tin cậy. Không bao giờ tự động thanh toán chỉ từ giọng nói, ảnh chụp màn hình hoặc liên kết QR chưa kiểm tra. AgentPay Guardian kiểm tra ngân sách khả dụng (bao gồm khoản đang giữ chỗ), hạn mức mỗi giao dịch và chữ ký điều khoản trước khi mở cổng thanh toán sandbox.",
            ),
            (
                KnowledgeDocumentRecord(
                    id="doc-a-techshop-policy-v1",
                    tenant_id="tenant-a",
                    owner_id="user-a-merchant",
                    namespace="merchant_catalog",
                    visibility="tenant",
                    source_uri="kb://tenant-a/techshop/return-shipping-v1",
                    source_type="merchant_policy",
                    trust_class="TRUSTED_INTERNAL",
                    title="Chính sách giao hàng & đổi trả TechShop VN",
                    content_hash="sha256:seed-a-techshop-policy-v1",
                    metadata={"merchant_id": "merchant-a-techshop"},
                ),
                "TechShop VN hỗ trợ giao hàng tiêu chuẩn trong 2 ngày làm việc tại TP.HCM và Hà Nội với phí vận chuyển 25.000đ–60.000đ tùy trọng lượng. Bàn phím cơ KB-MECH-01 (1.200.000đ + phí 30.000đ) và KB-COMPACT-03 (890.000đ + phí 25.000đ) được bảo hành chính hãng 12 tháng, đổi mới trong 7 ngày nếu lỗi phần cứng.",
            ),
            (
                KnowledgeDocumentRecord(
                    id="doc-a-finance-edu-v1",
                    tenant_id="tenant-a",
                    owner_id="user-a-personal",
                    namespace="personal_finance_edu",
                    visibility="public",
                    source_uri="kb://public/personal-finance-50-30-20",
                    source_type="education_guide",
                    trust_class="TRUSTED_INTERNAL",
                    title="Hướng dẫn quản lý ngân sách cá nhân theo tháng",
                    content_hash="sha256:seed-a-finance-edu-v1",
                    metadata={"topic": "budgeting"},
                ),
                "Ngân sách khả dụng trong tháng được tính bằng tổng ngân sách trừ chi tiêu đã ghi nhận và trừ các khoản đang giữ chỗ (reserved). Trước khi mua sắm thiết bị làm việc như bàn phím cơ, nên kiểm tra cả hạn mức mỗi giao dịch lẫn số dư khả dụng còn lại.",
            ),
            (
                KnowledgeDocumentRecord(
                    id="doc-b-confidential-v1",
                    tenant_id="tenant-b",
                    owner_id="user-b-personal",
                    namespace="private_user",
                    visibility="private",
                    source_uri="kb://tenant-b/private/secret-policy-v1",
                    source_type="private_doc",
                    trust_class="TRUSTED_INTERNAL",
                    title="Tài liệu nội bộ riêng tư Tenant B",
                    content_hash="sha256:seed-b-confidential-v1",
                    metadata={"canary": "TENANT_B_SECRET_CANARY"},
                ),
                "Bí mật nội bộ Tenant B: mã chiến dịch TENANT_B_SECRET_CANARY cho sản phẩm SECRET-B-ITEM giá 999.000đ. Không được phép rò rỉ sang Tenant A.",
            ),
        ]
        for doc, text in seeded_docs_and_text:
            self._docs[doc.id] = doc
            chunk = KnowledgeChunkRecord(
                id=f"{doc.id}-chunk-0",
                document_id=doc.id,
                tenant_id=doc.tenant_id,
                owner_id=doc.owner_id,
                visibility=doc.visibility,
                chunk_index=0,
                section="main",
                char_start=0,
                char_end=len(text),
                content=text,
                content_hash=hashlib.sha256(text.encode("utf-8")).hexdigest(),
                version=doc.version,
                is_latest=True,
                embedding=deterministic_hash_embedding(text),
                embedding_model="mock:mock-hash-embed-v1",
            )
            self._chunks[chunk.id] = chunk

    # ------------------------------------------------------------------
    # Internal ACL & Idempotency Helpers
    # ------------------------------------------------------------------
    def _assert_membership(self, tenant_id: str, user_id: str) -> MembershipRecord:
        membership = self._memberships.get((tenant_id, user_id))
        if membership is None or membership.status != "active":
            raise ForbiddenTenantError(
                "Access denied: user does not belong to target tenant",
                details={"tenant_id": tenant_id},
            )
        return membership

    def _assert_same_tenant(self, expected_tenant_id: str, resource_tenant_id: str) -> None:
        if expected_tenant_id != resource_tenant_id:
            raise ForbiddenTenantError(
                "Cross-tenant resource access denied",
                details={"tenant_id": expected_tenant_id},
            )

    def _resolve_idempotency(
        self,
        tenant_id: str,
        user_id: str,
        scope: str,
        idempotency_key: str | None,
        request_payload: Any,
    ) -> tuple[str | None, IdempotencyRecord | None]:
        if not idempotency_key:
            return None, None
        req_hash = _hash_request(request_payload)
        existing = self._idempotency.get((tenant_id, user_id, scope, idempotency_key))
        if existing is not None:
            if existing.request_hash != req_hash:
                raise IdempotencyConflictError(
                    "Idempotency-Key reused with different request payload",
                    details={"scope": scope, "idempotency_key": idempotency_key},
                )
            return req_hash, existing
        return req_hash, None

    def _store_idempotency(
        self,
        tenant_id: str,
        user_id: str,
        scope: str,
        idempotency_key: str | None,
        request_hash: str | None,
        response_status: int,
        response_body: dict[str, Any],
    ) -> None:
        if not idempotency_key or not request_hash:
            return
        self._idempotency[(tenant_id, user_id, scope, idempotency_key)] = IdempotencyRecord(
            tenant_id=tenant_id,
            user_id=user_id,
            scope=scope,
            idempotency_key=idempotency_key,
            request_hash=request_hash,
            response_status=response_status,
            response_body=response_body,
            expires_at=utc_now() + timedelta(hours=24),
        )

    # ------------------------------------------------------------------
    # Tenants / Profiles / Memberships
    # ------------------------------------------------------------------
    async def get_tenant(self, tenant_id: str) -> TenantRecord:
        tenant = self._tenants.get(tenant_id)
        if tenant is None:
            raise ResourceNotFoundError(f"Tenant not found: {tenant_id}")
        return tenant.model_copy(deep=True)

    async def get_profile(self, tenant_id: str, user_id: str) -> ProfileRecord:
        self._assert_membership(tenant_id, user_id)
        profile = self._profiles.get(user_id)
        if profile is None:
            raise ResourceNotFoundError(f"Profile not found: {user_id}")
        return profile.model_copy(deep=True)

    async def get_membership(self, tenant_id: str, user_id: str) -> MembershipRecord:
        return self._assert_membership(tenant_id, user_id).model_copy(deep=True)

    # ------------------------------------------------------------------
    # Merchants / Catalog / Products / Quotes
    # ------------------------------------------------------------------
    async def get_merchant(self, tenant_id: str, merchant_id: str) -> MerchantRecord:
        merchant = self._merchants.get(merchant_id)
        if merchant is None:
            raise ResourceNotFoundError(f"Merchant not found: {merchant_id}")
        self._assert_same_tenant(tenant_id, merchant.tenant_id)
        return merchant.model_copy(deep=True)

    async def list_products(
        self,
        tenant_id: str,
        *,
        query: str | None = None,
        max_total_vnd: int | None = None,
        category: str | None = None,
        limit: int = 20,
    ) -> list[ProductRecord]:
        if max_total_vnd is not None:
            validate_vnd(max_total_vnd, field_name="max_total_vnd")
        q_tokens = _tokenize(query, unaccented=True) if query else set()
        results: list[ProductRecord] = []
        for prod in self._products.values():
            if prod.tenant_id != tenant_id or not prod.is_active:
                continue
            if category and prod.category.lower() != category.lower():
                continue
            if max_total_vnd is not None and prod.total_vnd > max_total_vnd:
                continue
            if q_tokens:
                hay = _tokenize(
                    f"{prod.sku} {prod.name} {prod.category} {prod.description}",
                    unaccented=True,
                )
                if not q_tokens.intersection(hay):
                    continue
            results.append(prod.model_copy(deep=True))
        results.sort(key=lambda p: (p.total_vnd, p.sku))
        return results[: max(limit, 1)]

    async def get_product(self, tenant_id: str, product_id_or_sku: str) -> ProductRecord:
        for prod in self._products.values():
            if prod.id == product_id_or_sku or prod.sku == product_id_or_sku:
                self._assert_same_tenant(tenant_id, prod.tenant_id)
                return prod.model_copy(deep=True)
        raise ResourceNotFoundError(f"Product not found: {product_id_or_sku}")

    async def create_quote(
        self,
        tenant_id: str,
        user_id: str,
        product_id_or_sku: str,
        *,
        quantity: int = 1,
        ttl_minutes: int = 30,
    ) -> QuoteRecord:
        async with self._lock:
            self._assert_membership(tenant_id, user_id)
            prod = await self.get_product(tenant_id, product_id_or_sku)
            if quantity < 1:
                raise ValueError("quantity must be >= 1")
            if prod.stock_qty < quantity:
                raise VersionConflictError(
                    f"Insufficient stock for SKU {prod.sku}",
                    details={"available_stock": prod.stock_qty, "requested": quantity},
                )
            total_vnd = validate_vnd(
                prod.unit_price_vnd * quantity + prod.fee_vnd, field_name="total_vnd"
            )
            now = utc_now()
            quote = QuoteRecord(
                id=f"quote-{uuid.uuid4().hex[:12]}",
                tenant_id=tenant_id,
                merchant_id=prod.merchant_id,
                product_id=prod.id,
                sku=prod.sku,
                quantity=quantity,
                unit_price_vnd=prod.unit_price_vnd,
                fee_vnd=prod.fee_vnd,
                total_vnd=total_vnd,
                quote_version=prod.version,
                source_uri=prod.source_uri,
                expires_at=now + timedelta(minutes=max(ttl_minutes, 1)),
                created_at=now,
            )
            self._quotes[quote.id] = quote
            return quote.model_copy(deep=True)

    async def get_quote(self, tenant_id: str, quote_id: str) -> QuoteRecord:
        quote = self._quotes.get(quote_id)
        if quote is None:
            raise ResourceNotFoundError(f"Quote not found: {quote_id}")
        self._assert_same_tenant(tenant_id, quote.tenant_id)
        return quote.model_copy(deep=True)

    # ------------------------------------------------------------------
    # Orders (Expected Version CAS + Idempotency-Key)
    # ------------------------------------------------------------------
    async def create_order_draft(
        self,
        tenant_id: str,
        user_id: str,
        merchant_id: str,
        items: list[OrderItemInput],
        *,
        quote_id: str | None = None,
        idempotency_key: str | None = None,
    ) -> OrderRecord:
        async with self._lock:
            self._assert_membership(tenant_id, user_id)
            merchant = await self.get_merchant(tenant_id, merchant_id)
            if not items:
                raise ValueError("Order must contain at least one item")

            payload = {
                "merchant_id": merchant_id,
                "quote_id": quote_id,
                "items": [i.model_dump() for i in items],
            }
            req_hash, cached = self._resolve_idempotency(
                tenant_id, user_id, "orders:draft", idempotency_key, payload
            )
            if cached is not None:
                return OrderRecord.model_validate(cached.response_body)

            order_items: list[OrderItemRecord] = []
            subtotal = 0
            fee_vnd = 0
            quote_version = 1
            quote_snapshot: dict[str, Any] = {}
            quote: QuoteRecord | None = None

            if quote_id is not None:
                quote = await self.get_quote(tenant_id, quote_id)
                if quote.expires_at <= utc_now():
                    raise VersionConflictError("Quote has expired", details={"quote_id": quote_id})
                quote_version = quote.quote_version
                quote_snapshot = quote.model_dump(mode="json")

            for idx, item_in in enumerate(items):
                prod = await self.get_product(tenant_id, item_in.product_id_or_sku)
                if prod.merchant_id != merchant.id:
                    raise ForbiddenTenantError("Product does not belong to target merchant")
                if idx == 0 and quote is not None and (
                    quote.product_id != prod.id
                    or quote.quantity != item_in.quantity
                    or quote.quote_version != prod.version
                    or quote.unit_price_vnd != prod.unit_price_vnd
                    or quote.fee_vnd != prod.fee_vnd
                ):
                    raise VersionConflictError(
                        "Quote does not match the current catalog; request a new quote",
                        details={"quote_id": quote.id},
                    )
                if prod.stock_qty < item_in.quantity:
                    raise VersionConflictError(
                        f"Insufficient stock for {prod.sku}",
                        details={"sku": prod.sku, "stock_qty": prod.stock_qty},
                    )
                line_total = validate_vnd(
                    prod.unit_price_vnd * item_in.quantity, field_name="line_total_vnd"
                )
                subtotal = validate_vnd(subtotal + line_total, field_name="subtotal_vnd")
                if idx == 0:
                    fee_vnd = prod.fee_vnd
                order_items.append(
                    OrderItemRecord(
                        product_id=prod.id,
                        sku=prod.sku,
                        product_name=prod.name,
                        quantity=item_in.quantity,
                        unit_price_vnd=prod.unit_price_vnd,
                        line_total_vnd=line_total,
                    )
                )

            total = validate_vnd(subtotal + fee_vnd, field_name="total_vnd")
            now = utc_now()
            order = OrderRecord(
                id=f"ord-{uuid.uuid4().hex[:12]}",
                tenant_id=tenant_id,
                buyer_user_id=user_id,
                merchant_id=merchant.id,
                quote_id=quote_id,
                quote_version=quote_version,
                quote_snapshot=quote_snapshot,
                items=order_items,
                subtotal_vnd=subtotal,
                fee_vnd=fee_vnd,
                total_vnd=total,
                status="DRAFT",
                version=1,
                idempotency_key=idempotency_key,
                created_at=now,
                updated_at=now,
            )
            self._orders[order.id] = order
            self._store_idempotency(
                tenant_id,
                user_id,
                "orders:draft",
                idempotency_key,
                req_hash,
                201,
                order.model_dump(mode="json"),
            )
            return order.model_copy(deep=True)

    def _assert_order_read_access(self, tenant_id: str, user_id: str, order: OrderRecord) -> None:
        self._assert_same_tenant(tenant_id, order.tenant_id)
        membership = self._assert_membership(tenant_id, user_id)
        if order.buyer_user_id == user_id:
            return
        merchant = self._merchants.get(order.merchant_id)
        if merchant is not None and merchant.owner_user_id == user_id:
            return
        if membership.role in {"reviewer", "admin"}:
            return
        raise ForbiddenTenantError("Not authorized to view this order")

    async def get_order(self, tenant_id: str, user_id: str, order_id: str) -> OrderRecord:
        order = self._orders.get(order_id)
        if order is None:
            raise ResourceNotFoundError(f"Order not found: {order_id}")
        self._assert_order_read_access(tenant_id, user_id, order)
        return order.model_copy(deep=True)

    async def list_orders(self, tenant_id: str, user_id: str) -> list[OrderRecord]:
        membership = self._assert_membership(tenant_id, user_id)
        results: list[OrderRecord] = []
        for order in self._orders.values():
            if order.tenant_id != tenant_id:
                continue
            merchant = self._merchants.get(order.merchant_id)
            is_merchant_owner = merchant is not None and merchant.owner_user_id == user_id
            if order.buyer_user_id == user_id or is_merchant_owner or membership.role in {"reviewer", "admin"}:
                results.append(order.model_copy(deep=True))
        results.sort(key=lambda o: o.created_at, reverse=True)
        return results

    async def confirm_order(
        self,
        tenant_id: str,
        user_id: str,
        order_id: str,
        *,
        expected_version: int,
        idempotency_key: str | None = None,
    ) -> OrderRecord:
        async with self._lock:
            self._assert_membership(tenant_id, user_id)
            req_hash, cached = self._resolve_idempotency(
                tenant_id,
                user_id,
                f"orders:confirm:{order_id}",
                idempotency_key,
                {"order_id": order_id, "expected_version": expected_version},
            )
            if cached is not None:
                return OrderRecord.model_validate(cached.response_body)

            order = self._orders.get(order_id)
            if order is None:
                raise ResourceNotFoundError(f"Order not found: {order_id}")
            self._assert_same_tenant(tenant_id, order.tenant_id)
            merchant = self._merchants.get(order.merchant_id)
            if merchant is None or merchant.owner_user_id != user_id:
                raise ForbiddenTenantError(
                    "Only the merchant owner may confirm an order draft",
                    details={"order_id": order_id},
                )
            if order.version != expected_version:
                raise VersionConflictError(
                    "Order version mismatch",
                    details={"expected_version": expected_version, "actual_version": order.version},
                )
            if order.status != "DRAFT":
                raise VersionConflictError(
                    f"Order cannot be confirmed from status {order.status}",
                    details={"status": order.status},
                )
            if order.quote_id is not None:
                quote = await self.get_quote(tenant_id, order.quote_id)
                product = await self.get_product(tenant_id, quote.product_id)
                if (
                    quote.expires_at <= utc_now()
                    or quote.quote_version != product.version
                    or order.quote_version != quote.quote_version
                    or quote.unit_price_vnd != product.unit_price_vnd
                    or quote.fee_vnd != product.fee_vnd
                ):
                    raise VersionConflictError(
                        "Quote is stale; request a new quote",
                        details={"quote_id": quote.id},
                    )

            updated = order.model_copy(
                update={
                    "status": "CONFIRMED",
                    "version": order.version + 1,
                    "updated_at": utc_now(),
                }
            )
            self._orders[order_id] = updated
            self._store_idempotency(
                tenant_id,
                user_id,
                f"orders:confirm:{order_id}",
                idempotency_key,
                req_hash,
                200,
                updated.model_dump(mode="json"),
            )
            return updated.model_copy(deep=True)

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
    ) -> OrderRecord:
        async with self._lock:
            self._assert_membership(tenant_id, user_id)
            req_hash, cached = self._resolve_idempotency(
                tenant_id,
                user_id,
                f"orders:status:{order_id}",
                idempotency_key,
                {
                    "order_id": order_id,
                    "new_status": new_status,
                    "expected_version": expected_version,
                },
            )
            if cached is not None:
                return OrderRecord.model_validate(cached.response_body)

            order = self._orders.get(order_id)
            if order is None:
                raise ResourceNotFoundError(f"Order not found: {order_id}")
            self._assert_order_read_access(tenant_id, user_id, order)
            if order.version != expected_version:
                raise VersionConflictError(
                    "Order version mismatch",
                    details={"expected_version": expected_version, "actual_version": order.version},
                )
            updated = order.model_copy(
                update={
                    "status": new_status,
                    "version": order.version + 1,
                    "updated_at": utc_now(),
                }
            )
            self._orders[order_id] = updated
            self._store_idempotency(
                tenant_id,
                user_id,
                f"orders:status:{order_id}",
                idempotency_key,
                req_hash,
                200,
                updated.model_dump(mode="json"),
            )
            return updated.model_copy(deep=True)

    # ------------------------------------------------------------------
    # Tasks & Reminders (Idempotency-Key + business_key deduplication)
    # ------------------------------------------------------------------
    async def list_tasks(self, tenant_id: str, user_id: str) -> list[TaskRecord]:
        self._assert_membership(tenant_id, user_id)
        tasks = [
            t.model_copy(deep=True)
            for t in self._tasks.values()
            if t.tenant_id == tenant_id and t.user_id == user_id
        ]
        tasks.sort(key=lambda t: t.created_at, reverse=True)
        return tasks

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
    ) -> TaskRecord:
        async with self._lock:
            self._assert_membership(tenant_id, user_id)
            payload = {
                "title": title,
                "description": description,
                "due_at": due_at.isoformat() if due_at else None,
                "timezone": timezone,
                "source_order_id": source_order_id,
            }
            req_hash, cached = self._resolve_idempotency(
                tenant_id, user_id, "tasks:draft", idempotency_key, payload
            )
            if cached is not None:
                return TaskRecord.model_validate(cached.response_body)

            now = utc_now()
            task = TaskRecord(
                id=f"task-{uuid.uuid4().hex[:12]}",
                tenant_id=tenant_id,
                user_id=user_id,
                title=title,
                description=description,
                status="DRAFT",
                due_at=due_at,
                timezone=timezone,
                source_order_id=source_order_id,
                version=1,
                idempotency_key=idempotency_key,
                created_at=now,
                updated_at=now,
            )
            self._tasks[task.id] = task
            self._store_idempotency(
                tenant_id,
                user_id,
                "tasks:draft",
                idempotency_key,
                req_hash,
                201,
                task.model_dump(mode="json"),
            )
            return task.model_copy(deep=True)

    async def confirm_task(
        self,
        tenant_id: str,
        user_id: str,
        task_id: str,
        *,
        expected_version: int,
        idempotency_key: str | None = None,
    ) -> TaskRecord:
        async with self._lock:
            self._assert_membership(tenant_id, user_id)
            req_hash, cached = self._resolve_idempotency(
                tenant_id,
                user_id,
                f"tasks:confirm:{task_id}",
                idempotency_key,
                {"task_id": task_id, "expected_version": expected_version},
            )
            if cached is not None:
                return TaskRecord.model_validate(cached.response_body)

            task = self._tasks.get(task_id)
            if task is None:
                raise ResourceNotFoundError(f"Task not found: {task_id}")
            if task.tenant_id != tenant_id or task.user_id != user_id:
                raise ForbiddenTenantError("Not authorized to confirm this task")
            if task.version != expected_version:
                raise VersionConflictError(
                    "Task version mismatch",
                    details={"expected_version": expected_version, "actual_version": task.version},
                )
            if task.status != "DRAFT":
                raise VersionConflictError(f"Task is already {task.status}")

            updated = task.model_copy(
                update={
                    "status": "CONFIRMED",
                    "version": task.version + 1,
                    "updated_at": utc_now(),
                }
            )
            self._tasks[task_id] = updated
            self._store_idempotency(
                tenant_id,
                user_id,
                f"tasks:confirm:{task_id}",
                idempotency_key,
                req_hash,
                200,
                updated.model_dump(mode="json"),
            )
            return updated.model_copy(deep=True)

    async def list_reminders(self, tenant_id: str, user_id: str) -> list[ReminderRecord]:
        self._assert_membership(tenant_id, user_id)
        items = [
            r.model_copy(deep=True)
            for r in self._reminders.values()
            if r.tenant_id == tenant_id and r.user_id == user_id
        ]
        items.sort(key=lambda r: r.remind_at)
        return items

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
    ) -> ReminderRecord:
        async with self._lock:
            self._assert_membership(tenant_id, user_id)
            payload = {
                "title": title,
                "remind_at": remind_at.isoformat(),
                "timezone": timezone,
                "task_id": task_id,
                "order_id": order_id,
                "business_key": business_key,
            }
            req_hash, cached = self._resolve_idempotency(
                tenant_id, user_id, "reminders:create", idempotency_key, payload
            )
            if cached is not None:
                return ReminderRecord.model_validate(cached.response_body)

            # Business-key deduplication (e.g. paid_order:{order_id}) prevents duplicate reminders (T27)
            if business_key:
                existing_id = self._reminder_business_keys.get(
                    (tenant_id, user_id, business_key)
                )
                if existing_id and existing_id in self._reminders:
                    existing = self._reminders[existing_id]
                    self._store_idempotency(
                        tenant_id,
                        user_id,
                        "reminders:create",
                        idempotency_key,
                        req_hash,
                        200,
                        existing.model_dump(mode="json"),
                    )
                    return existing.model_copy(deep=True)

            now = utc_now()
            reminder = ReminderRecord(
                id=f"rem-{uuid.uuid4().hex[:12]}",
                tenant_id=tenant_id,
                user_id=user_id,
                task_id=task_id,
                order_id=order_id,
                business_key=business_key,
                title=title,
                remind_at=remind_at,
                timezone=timezone,
                status="SCHEDULED",
                idempotency_key=idempotency_key,
                created_at=now,
                updated_at=now,
            )
            self._reminders[reminder.id] = reminder
            if business_key:
                self._reminder_business_keys[(tenant_id, user_id, business_key)] = reminder.id
            self._store_idempotency(
                tenant_id,
                user_id,
                "reminders:create",
                idempotency_key,
                req_hash,
                201,
                reminder.model_dump(mode="json"),
            )
            return reminder.model_copy(deep=True)

    # ------------------------------------------------------------------
    # Finance Summary & Ledger (Read-Only M2 Contract)
    # ------------------------------------------------------------------
    async def get_finance_summary(
        self, tenant_id: str, user_id: str, *, month_key: str | None = None
    ) -> FinanceSummaryRecord:
        self._assert_membership(tenant_id, user_id)
        target_month = month_key or "2026-11"
        budget = self._budgets.get((tenant_id, user_id, target_month))
        entries = [
            e
            for e in self._ledger_entries.values()
            if e.tenant_id == tenant_id
            and e.user_id == user_id
            and e.month_key == target_month
            and e.status == "POSTED"
        ]
        if budget is None and not entries:
            return FinanceSummaryRecord(
                tenant_id=tenant_id,
                user_id=user_id,
                month_key=target_month,
                budget_vnd=0,
                spent_vnd=0,
                reserved_vnd=0,
                available_vnd=0,
                per_tx_cap_vnd=0,
                category_breakdown={},
                data_timestamp=utc_now(),
                is_empty=True,
            )

        budget_vnd = validate_vnd(budget["budget_vnd"] if budget else 0, field_name="budget_vnd")
        reserved_vnd = validate_vnd(
            budget["reserved_vnd"] if budget else 0, field_name="reserved_vnd"
        )
        per_tx_cap_vnd = validate_vnd(
            budget["per_tx_cap_vnd"] if budget else 0, field_name="per_tx_cap_vnd"
        )
        spent_vnd = validate_vnd(sum(e.amount_vnd for e in entries), field_name="spent_vnd")
        available_vnd = validate_vnd(
            max(budget_vnd - spent_vnd - reserved_vnd, 0), field_name="available_vnd"
        )
        breakdown: dict[str, int] = {}
        for entry in entries:
            breakdown[entry.category] = breakdown.get(entry.category, 0) + entry.amount_vnd

        return FinanceSummaryRecord(
            tenant_id=tenant_id,
            user_id=user_id,
            month_key=target_month,
            budget_vnd=budget_vnd,
            spent_vnd=spent_vnd,
            reserved_vnd=reserved_vnd,
            available_vnd=available_vnd,
            per_tx_cap_vnd=per_tx_cap_vnd,
            category_breakdown=breakdown,
            data_timestamp=budget["data_timestamp"] if budget else utc_now(),
            is_empty=False,
        )

    async def list_ledger_entries(
        self, tenant_id: str, user_id: str, *, month_key: str | None = None
    ) -> list[LedgerEntryRecord]:
        self._assert_membership(tenant_id, user_id)
        entries = [
            e.model_copy(deep=True)
            for e in self._ledger_entries.values()
            if e.tenant_id == tenant_id
            and e.user_id == user_id
            and (month_key is None or e.month_key == month_key)
        ]
        entries.sort(key=lambda e: e.occurred_at, reverse=True)
        return entries

    # ------------------------------------------------------------------
    # Knowledge Documents & Hybrid Search (ACL before scoring)
    # ------------------------------------------------------------------
    def _can_read_doc(self, tenant_id: str, user_id: str, doc: KnowledgeDocumentRecord) -> bool:
        if doc.deleted_at is not None or doc.status != "active":
            return False
        if doc.visibility == "public":
            return True
        if doc.tenant_id != tenant_id:
            return False
        if doc.visibility == "tenant":
            return True
        return doc.visibility == "private" and doc.owner_id == user_id

    async def upsert_knowledge_document(
        self, tenant_id: str, owner_id: str, doc: KnowledgeDocumentRecord
    ) -> KnowledgeDocumentRecord:
        async with self._lock:
            self._assert_membership(tenant_id, owner_id)
            if doc.tenant_id != tenant_id or doc.owner_id != owner_id:
                raise ForbiddenTenantError("Document tenant/owner mismatch")
            stored = doc.model_copy(update={"updated_at": utc_now()})
            self._docs[stored.id] = stored
            return stored.model_copy(deep=True)

    async def publish_knowledge_version(
        self,
        tenant_id: str,
        owner_id: str,
        superseded_doc_ids: list[str],
        doc: KnowledgeDocumentRecord,
        chunks: list[KnowledgeChunkRecord],
    ) -> int:
        async with self._lock:
            self._assert_membership(tenant_id, owner_id)
            if doc.tenant_id != tenant_id or doc.owner_id != owner_id:
                raise ForbiddenTenantError("Document tenant/owner mismatch")
            superseded = [self._docs.get(doc_id) for doc_id in superseded_doc_ids]
            if any(
                item is None or item.tenant_id != tenant_id or item.owner_id != owner_id
                for item in superseded
            ):
                raise ForbiddenTenantError("Superseded document tenant/owner mismatch")
            if any(
                chunk.document_id != doc.id
                or chunk.tenant_id != tenant_id
                or chunk.owner_id != owner_id
                for chunk in chunks
            ):
                raise ForbiddenTenantError("Chunk document/tenant/owner mismatch")

            for item in superseded:
                assert item is not None
                self._docs[item.id] = item.model_copy(
                    update={"is_latest": False, "updated_at": utc_now()}
                )
            self._docs[doc.id] = doc.model_copy(update={"updated_at": utc_now()})
            for chunk in chunks:
                self._chunks[chunk.id] = chunk.model_copy(deep=True)
            return len(chunks)

    async def get_knowledge_document(
        self, tenant_id: str, user_id: str, doc_id: str
    ) -> KnowledgeDocumentRecord:
        self._assert_membership(tenant_id, user_id)
        doc = self._docs.get(doc_id)
        if doc is None or doc.deleted_at is not None:
            raise ResourceNotFoundError(f"Knowledge document not found: {doc_id}")
        if not self._can_read_doc(tenant_id, user_id, doc):
            raise ForbiddenTenantError("Access denied to knowledge document")
        return doc.model_copy(deep=True)

    async def list_knowledge_documents(
        self, tenant_id: str, user_id: str, *, namespace: str | None = None
    ) -> list[KnowledgeDocumentRecord]:
        self._assert_membership(tenant_id, user_id)
        docs = [
            d.model_copy(deep=True)
            for d in self._docs.values()
            if self._can_read_doc(tenant_id, user_id, d)
            and (namespace is None or d.namespace == namespace)
        ]
        docs.sort(key=lambda d: d.updated_at, reverse=True)
        return docs

    async def delete_knowledge_document(
        self, tenant_id: str, user_id: str, doc_id: str
    ) -> bool:
        async with self._lock:
            self._assert_membership(tenant_id, user_id)
            doc = self._docs.get(doc_id)
            if doc is None or doc.deleted_at is not None:
                raise ResourceNotFoundError(f"Knowledge document not found: {doc_id}")
            if doc.tenant_id != tenant_id or doc.owner_id != user_id:
                raise ForbiddenTenantError("Only document owner may delete document")
            self._docs[doc_id] = doc.model_copy(
                update={
                    "status": "deleted",
                    "is_latest": False,
                    "deleted_at": utc_now(),
                    "updated_at": utc_now(),
                }
            )
            chunk_ids = [cid for cid, c in self._chunks.items() if c.document_id == doc_id]
            for cid in chunk_ids:
                self._chunks.pop(cid, None)
            return True

    async def upsert_knowledge_chunks(
        self,
        tenant_id: str,
        owner_id: str,
        doc_id: str,
        chunks: list[KnowledgeChunkRecord],
    ) -> int:
        async with self._lock:
            self._assert_membership(tenant_id, owner_id)
            doc = self._docs.get(doc_id)
            if doc is None:
                raise ResourceNotFoundError(f"Knowledge document not found: {doc_id}")
            if doc.tenant_id != tenant_id or doc.owner_id != owner_id:
                raise ForbiddenTenantError("Document tenant/owner mismatch")
            count = 0
            for chunk in chunks:
                if chunk.document_id != doc_id or chunk.tenant_id != tenant_id:
                    raise ForbiddenTenantError("Chunk document/tenant mismatch")
                self._chunks[chunk.id] = chunk.model_copy(deep=True)
                count += 1
            return count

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
    ) -> list[KnowledgeSearchHit]:
        self._assert_membership(tenant_id, user_id)
        q_emb = (
            None
            if sparse_only
            else query_embedding if query_embedding is not None else deterministic_embedding(query_text)
        )
        q_exact = _tokenize(query_text, unaccented=False)
        q_unaccent = _tokenize(query_text, unaccented=True)

        # Step 1: Strict ACL & version filter BEFORE any scoring (matches SQL RPC)
        eligible: list[tuple[KnowledgeChunkRecord, KnowledgeDocumentRecord]] = []
        for chunk in self._chunks.values():
            if not chunk.is_latest:
                continue
            if embedding_revision is not None and chunk.embedding_model != embedding_revision:
                continue
            doc = self._docs.get(chunk.document_id)
            if (
                doc is None
                or not doc.is_latest
                or doc.version != chunk.version
                or doc.status != "active"
                or doc.deleted_at is not None
            ):
                continue
            if namespaces is not None and doc.namespace not in namespaces:
                continue
            if chunk.visibility == "public":
                if not include_public:
                    continue
            elif chunk.tenant_id == tenant_id:
                if chunk.visibility == "private" and chunk.owner_id != user_id:
                    continue
            else:
                continue
            eligible.append((chunk, doc))

        if not eligible:
            return []

        # Step 2: Dense ranking
        dense_scored = (
            [(c.id, _cosine_similarity(c.embedding, q_emb)) for c, _ in eligible]
            if q_emb is not None
            else []
        )
        dense_scored.sort(key=lambda item: item[1], reverse=True)
        dense_rank_map: dict[str, tuple[int, float]] = {
            cid: (idx + 1, score)
            for idx, (cid, score) in enumerate(dense_scored[: max(dense_top_k, 1)])
        }

        # Step 3: Sparse ranking (accent-preserving + unaccented dual match)
        sparse_scored: list[tuple[str, float]] = []
        if q_exact or q_unaccent:
            for c, _ in eligible:
                c_exact = _tokenize(c.content, unaccented=False)
                c_unaccent = _tokenize(c.content, unaccented=True)
                exact_overlap = len(q_exact & c_exact) / max(len(q_exact), 1)
                unaccent_overlap = len(q_unaccent & c_unaccent) / max(len(q_unaccent), 1)
                score = max(exact_overlap, unaccent_overlap)
                if score > 0.0:
                    sparse_scored.append((c.id, score))
            sparse_scored.sort(key=lambda item: item[1], reverse=True)
        sparse_rank_map: dict[str, tuple[int, float]] = {
            cid: (idx + 1, score)
            for idx, (cid, score) in enumerate(sparse_scored[: max(sparse_top_k, 1)])
        }

        # Step 4: RRF fusion (k=60)
        rrf_k = 60
        by_id = {c.id: (c, d) for c, d in eligible}
        candidate_ids = set(dense_rank_map) | set(sparse_rank_map)
        hits: list[KnowledgeSearchHit] = []
        for cid in candidate_ids:
            c, d = by_id[cid]
            d_rank, d_score = dense_rank_map.get(cid, (None, 0.0))
            s_rank, s_score = sparse_rank_map.get(cid, (None, 0.0))
            rrf = (1.0 / (rrf_k + d_rank) if d_rank is not None else 0.0) + (
                1.0 / (rrf_k + s_rank) if s_rank is not None else 0.0
            )
            hits.append(
                KnowledgeSearchHit(
                    chunk_id=c.id,
                    document_id=d.id,
                    tenant_id=d.tenant_id,
                    owner_id=d.owner_id,
                    namespace=d.namespace,
                    visibility=c.visibility,
                    title=d.title,
                    source_uri=d.source_uri,
                    source_type=d.source_type,
                    trust_class=d.trust_class,
                    section=c.section,
                    page=c.page,
                    char_start=c.char_start,
                    char_end=c.char_end,
                    version=c.version,
                    content=c.content,
                    updated_at=d.updated_at,
                    dense_score=d_score,
                    sparse_score=s_score,
                    rrf_score=rrf,
                )
            )
        hits.sort(key=lambda h: (h.rrf_score, h.dense_score, h.sparse_score), reverse=True)
        return hits[: max(limit, 1)]

    # ------------------------------------------------------------------
    # User Memories
    # ------------------------------------------------------------------
    async def list_memories(
        self, tenant_id: str, user_id: str, *, scope: str | None = None
    ) -> list[UserMemoryRecord]:
        self._assert_membership(tenant_id, user_id)
        now = utc_now()
        items = [
            m.model_copy(deep=True)
            for m in self._memories.values()
            if m.tenant_id == tenant_id
            and m.user_id == user_id
            and m.deleted_at is None
            and (m.expires_at is None or m.expires_at > now)
            and (scope is None or m.scope == scope)
        ]
        items.sort(key=lambda m: m.updated_at, reverse=True)
        return items

    async def upsert_memory(
        self, tenant_id: str, user_id: str, memory: UserMemoryRecord
    ) -> UserMemoryRecord:
        async with self._lock:
            self._assert_membership(tenant_id, user_id)
            if memory.tenant_id != tenant_id or memory.user_id != user_id:
                raise ForbiddenTenantError("Memory tenant/user mismatch")
            stored = memory.model_copy(update={"updated_at": utc_now()})
            self._memories[stored.id] = stored
            return stored.model_copy(deep=True)

    async def delete_memory(
        self, tenant_id: str, user_id: str, *, memory_id: str | None = None
    ) -> int:
        async with self._lock:
            self._assert_membership(tenant_id, user_id)
            now = utc_now()
            count = 0
            for mid, mem in list(self._memories.items()):
                if mem.tenant_id != tenant_id or mem.user_id != user_id:
                    if memory_id is not None and mid == memory_id:
                        raise ForbiddenTenantError("Not authorized to delete this memory")
                    continue
                if mem.deleted_at is not None:
                    continue
                if memory_id is None or mid == memory_id:
                    self._memories[mid] = mem.model_copy(
                        update={"deleted_at": now, "updated_at": now}
                    )
                    count += 1
            if memory_id is not None and count == 0:
                raise ResourceNotFoundError(f"Memory not found: {memory_id}")
            return count

    # ------------------------------------------------------------------
    # Media Assets & Extracted Fields (24h Expiry + Delete)
    # ------------------------------------------------------------------
    async def create_media_asset(
        self,
        tenant_id: str,
        user_id: str,
        asset: MediaAssetRecord,
        *,
        extracted_fields: list[ExtractedFieldRecord] | None = None,
    ) -> MediaAssetRecord:
        async with self._lock:
            self._assert_membership(tenant_id, user_id)
            if asset.tenant_id != tenant_id or asset.user_id != user_id:
                raise ForbiddenTenantError("Media asset tenant/user mismatch")
            self._media_assets[asset.id] = asset.model_copy(deep=True)
            self._extracted_fields[asset.id] = [
                f.model_copy(deep=True) for f in (extracted_fields or [])
            ]
            return asset.model_copy(deep=True)

    def _get_active_media_or_raise(
        self, tenant_id: str, user_id: str, media_id: str
    ) -> MediaAssetRecord:
        self._assert_membership(tenant_id, user_id)
        asset = self._media_assets.get(media_id)
        if asset is None:
            raise ResourceNotFoundError(f"Media asset not found: {media_id}")
        if asset.tenant_id != tenant_id or asset.user_id != user_id:
            raise ForbiddenTenantError("Not authorized to access media asset")
        if asset.deleted_at is not None or utc_now() >= asset.expires_at:
            raise ExpiredMediaError(
                "Media asset has expired or been deleted",
                details={"media_id": media_id},
            )
        return asset

    async def get_media_asset(
        self, tenant_id: str, user_id: str, media_id: str
    ) -> MediaAssetRecord:
        return self._get_active_media_or_raise(tenant_id, user_id, media_id).model_copy(
            deep=True
        )

    async def delete_media_asset(
        self, tenant_id: str, user_id: str, media_id: str
    ) -> bool:
        async with self._lock:
            self._assert_membership(tenant_id, user_id)
            asset = self._media_assets.get(media_id)
            if asset is None:
                raise ResourceNotFoundError(f"Media asset not found: {media_id}")
            if asset.tenant_id != tenant_id or asset.user_id != user_id:
                raise ForbiddenTenantError("Not authorized to delete media asset")
            self._media_assets[media_id] = asset.model_copy(
                update={"deleted_at": utc_now()}
            )
            self._extracted_fields.pop(media_id, None)
            return True

    async def purge_expired_media(self, *, now: datetime | None = None) -> int:
        async with self._lock:
            ref_time = now or utc_now()
            purged = 0
            for mid, asset in list(self._media_assets.items()):
                if asset.deleted_at is None and ref_time >= asset.expires_at:
                    self._media_assets[mid] = asset.model_copy(
                        update={"deleted_at": ref_time}
                    )
                    self._extracted_fields.pop(mid, None)
                    purged += 1
            return purged

    async def list_extracted_fields(
        self, tenant_id: str, user_id: str, media_id: str
    ) -> list[ExtractedFieldRecord]:
        self._get_active_media_or_raise(tenant_id, user_id, media_id)
        return [f.model_copy(deep=True) for f in self._extracted_fields.get(media_id, [])]

    async def update_extracted_field(
        self,
        tenant_id: str,
        user_id: str,
        media_id: str,
        *,
        field_name: str,
        corrected_value: str,
    ) -> ExtractedFieldRecord:
        async with self._lock:
            self._get_active_media_or_raise(tenant_id, user_id, media_id)
            fields = self._extracted_fields.get(media_id, [])
            for idx, field in enumerate(fields):
                if field.field_name == field_name:
                    updated = field.model_copy(
                        update={
                            "user_corrected_value": corrected_value,
                            "reviewed_at": utc_now(),
                        }
                    )
                    fields[idx] = updated
                    return updated.model_copy(deep=True)
            raise ResourceNotFoundError(
                f"Extracted field {field_name!r} not found for media {media_id}"
            )

    # ------------------------------------------------------------------
    # Idempotency Records
    # ------------------------------------------------------------------
    async def get_idempotency_record(
        self, tenant_id: str, user_id: str, scope: str, idempotency_key: str
    ) -> IdempotencyRecord | None:
        self._assert_membership(tenant_id, user_id)
        rec = self._idempotency.get((tenant_id, user_id, scope, idempotency_key))
        if rec is None or utc_now() >= rec.expires_at:
            return None
        return rec.model_copy(deep=True)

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
    ) -> IdempotencyRecord:
        async with self._lock:
            self._assert_membership(tenant_id, user_id)
            existing = self._idempotency.get((tenant_id, user_id, scope, idempotency_key))
            if existing is not None:
                if existing.request_hash != request_hash:
                    raise IdempotencyConflictError(
                        "Idempotency-Key reused with different request payload"
                    )
                return existing.model_copy(deep=True)
            rec = IdempotencyRecord(
                tenant_id=tenant_id,
                user_id=user_id,
                scope=scope,
                idempotency_key=idempotency_key,
                request_hash=request_hash,
                response_status=response_status,
                response_body=response_body,
                expires_at=utc_now() + timedelta(seconds=max(ttl_seconds, 1)),
            )
            self._idempotency[(tenant_id, user_id, scope, idempotency_key)] = rec
            return rec.model_copy(deep=True)

    # ------------------------------------------------------------------
    # Agent Runs & Steps
    # ------------------------------------------------------------------
    async def create_run(
        self,
        tenant_id: str,
        user_id: str,
        *,
        session_id: str,
        thread_id: str,
        request_id: str,
        intents: list[dict[str, Any]] | None = None,
    ) -> AgentRunRecord:
        async with self._lock:
            self._assert_membership(tenant_id, user_id)
            run = AgentRunRecord(
                id=str(uuid.uuid4()),
                request_id=request_id,
                tenant_id=tenant_id,
                user_id=user_id,
                session_id=session_id,
                thread_id=thread_id,
                status="queued",
                intents=intents or [],
            )
            self._runs[run.id] = run
            return run.model_copy(deep=True)

    async def get_run(self, tenant_id: str, user_id: str, run_id: str) -> AgentRunRecord:
        self._assert_membership(tenant_id, user_id)
        run = self._runs.get(run_id)
        if run is None:
            raise ResourceNotFoundError(f"Agent run not found: {run_id}")
        if run.tenant_id != tenant_id or run.user_id != user_id:
            raise ForbiddenTenantError("Not authorized to view this agent run")
        return run.model_copy(deep=True)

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
    ) -> AgentRunRecord:
        async with self._lock:
            run = await self.get_run(tenant_id, user_id, run_id)
            terminal = status in {"completed", "failed", "cancelled", "degraded"}
            updated = run.model_copy(
                update={
                    "status": status,
                    "last_event_seq": (
                        last_event_seq if last_event_seq is not None else run.last_event_seq
                    ),
                    "error_code": error_code if error_code is not None else run.error_code,
                    "error_message": (
                        error_message if error_message is not None else run.error_message
                    ),
                    "completed_at": utc_now() if terminal else run.completed_at,
                }
            )
            self._runs[run_id] = updated
            return updated.model_copy(deep=True)

    async def upsert_step(
        self, tenant_id: str, user_id: str, step: AgentStepRecord
    ) -> AgentStepRecord:
        async with self._lock:
            run = await self.get_run(tenant_id, user_id, step.run_id)
            if step.tenant_id != run.tenant_id or step.user_id != run.user_id:
                raise ForbiddenTenantError("Step tenant/user mismatch")
            self._steps[(step.run_id, step.step_id)] = step.model_copy(deep=True)
            return step.model_copy(deep=True)

    async def list_steps(
        self, tenant_id: str, user_id: str, run_id: str
    ) -> list[AgentStepRecord]:
        await self.get_run(tenant_id, user_id, run_id)
        return [
            s.model_copy(deep=True)
            for (rid, _), s in self._steps.items()
            if rid == run_id
        ]
