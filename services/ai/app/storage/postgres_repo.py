"""Async PostgreSQL / Supabase repository implementing RepositoryPort via psycopg."""

from __future__ import annotations

import hashlib
import json
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from typing import Any, AsyncIterator, Literal

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import AsyncConnectionPool

from app.core.money import validate_vnd
from app.media.storage import PrivateMediaStorage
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


def _hash_request(payload: Any) -> str:
    encoded = json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _format_pgvector(vec: list[float]) -> str:
    return "[" + ",".join(f"{float(x):.8f}" for x in vec) + "]"


class PostgresRepository(RepositoryPort):
    """Real psycopg async repository backed by Supabase Postgres + pgvector."""

    def __init__(
        self,
        database_url: str,
        *,
        min_size: int = 1,
        max_size: int = 10,
        media_storage: PrivateMediaStorage | None = None,
    ) -> None:
        if not database_url.strip():
            raise ValueError("database_url must be non-empty for PostgresRepository")
        self._database_url = database_url
        self._pool: AsyncConnectionPool | None = None
        self._min_size = min_size
        self._max_size = max_size
        self.media_storage = media_storage

    async def open(self) -> None:
        if self._pool is None:
            self._pool = AsyncConnectionPool(
                conninfo=self._database_url,
                min_size=self._min_size,
                max_size=self._max_size,
                open=False,
                kwargs={"row_factory": dict_row},
            )
            await self._pool.open()

    async def close(self) -> None:
        if self._pool is not None:
            await self._pool.close()
            self._pool = None

    @asynccontextmanager
    async def _scoped_cursor(
        self, tenant_id: str | None = None, user_id: str | None = None
    ) -> AsyncIterator[psycopg.AsyncCursor[dict[str, Any]]]:
        if self._pool is None:
            await self.open()
        assert self._pool is not None
        async with self._pool.connection() as conn:
            async with conn.transaction():
                async with conn.cursor(row_factory=dict_row) as cur:
                    if tenant_id is not None or user_id is not None:
                        await cur.execute(
                            "SELECT set_config('app.current_tenant_id', %s, true), "
                            "set_config('app.current_user_id', %s, true)",
                            (tenant_id or "", user_id or ""),
                        )
                    yield cur

    async def _assert_membership(
        self, cur: psycopg.AsyncCursor[dict[str, Any]], tenant_id: str, user_id: str
    ) -> MembershipRecord:
        await cur.execute(
            """
            SELECT tenant_id, user_id, role, status
            FROM public.memberships
            WHERE tenant_id = %s AND user_id = %s AND status = 'active'
            """,
            (tenant_id, user_id),
        )
        row = await cur.fetchone()
        if row is None:
            raise ForbiddenTenantError(
                "Access denied: user does not belong to target tenant",
                details={"tenant_id": tenant_id},
            )
        return MembershipRecord(**row)

    async def _check_idempotency(
        self,
        cur: psycopg.AsyncCursor[dict[str, Any]],
        tenant_id: str,
        user_id: str,
        scope: str,
        idempotency_key: str | None,
        payload: Any,
    ) -> tuple[str | None, IdempotencyRecord | None]:
        if not idempotency_key:
            return None, None
        req_hash = _hash_request(payload)
        await cur.execute(
            """
            SELECT tenant_id, user_id, scope, idempotency_key, request_hash,
                   response_status, response_body, created_at, expires_at
            FROM public.idempotency_records
            WHERE tenant_id = %s AND user_id = %s AND scope = %s AND idempotency_key = %s
              AND expires_at > NOW()
            """,
            (tenant_id, user_id, scope, idempotency_key),
        )
        row = await cur.fetchone()
        if row is not None:
            if row["request_hash"] != req_hash:
                raise IdempotencyConflictError(
                    "Idempotency-Key reused with different request payload",
                    details={"scope": scope, "idempotency_key": idempotency_key},
                )
            return req_hash, IdempotencyRecord(**row)
        return req_hash, None

    async def _save_idempotency(
        self,
        cur: psycopg.AsyncCursor[dict[str, Any]],
        tenant_id: str,
        user_id: str,
        scope: str,
        idempotency_key: str | None,
        request_hash: str | None,
        response_status: int,
        response_body: dict[str, Any],
        ttl_seconds: int = 86400,
    ) -> None:
        if not idempotency_key or not request_hash:
            return
        await cur.execute(
            """
            INSERT INTO public.idempotency_records (
                tenant_id, user_id, scope, idempotency_key, request_hash,
                response_status, response_body, expires_at
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, NOW() + (%s || ' seconds')::interval)
            ON CONFLICT (tenant_id, user_id, scope, idempotency_key) DO NOTHING
            """,
            (
                tenant_id,
                user_id,
                scope,
                idempotency_key,
                request_hash,
                response_status,
                Jsonb(response_body),
                str(max(ttl_seconds, 1)),
            ),
        )

    # ------------------------------------------------------------------
    # Tenants / Profiles / Memberships
    # ------------------------------------------------------------------
    async def get_tenant(self, tenant_id: str) -> TenantRecord:
        async with self._scoped_cursor(tenant_id=tenant_id) as cur:
            await cur.execute(
                "SELECT id, slug, name, locale, status, created_at, updated_at FROM public.tenants WHERE id = %s",
                (tenant_id,),
            )
            row = await cur.fetchone()
            if row is None:
                raise ResourceNotFoundError(f"Tenant not found: {tenant_id}")
            return TenantRecord(**row)

    async def get_profile(self, tenant_id: str, user_id: str) -> ProfileRecord:
        async with self._scoped_cursor(tenant_id, user_id) as cur:
            await self._assert_membership(cur, tenant_id, user_id)
            await cur.execute(
                "SELECT id, email, display_name, locale, timezone, created_at FROM public.profiles WHERE id = %s",
                (user_id,),
            )
            row = await cur.fetchone()
            if row is None:
                raise ResourceNotFoundError(f"Profile not found: {user_id}")
            return ProfileRecord(**row)

    async def get_membership(self, tenant_id: str, user_id: str) -> MembershipRecord:
        async with self._scoped_cursor(tenant_id, user_id) as cur:
            return await self._assert_membership(cur, tenant_id, user_id)

    # ------------------------------------------------------------------
    # Merchants / Catalog / Products / Quotes
    # ------------------------------------------------------------------
    async def get_merchant(self, tenant_id: str, merchant_id: str) -> MerchantRecord:
        async with self._scoped_cursor(tenant_id=tenant_id) as cur:
            await cur.execute(
                """
                SELECT id, tenant_id, owner_user_id, display_name, masked_account_ref, status, verified
                FROM public.merchants
                WHERE id = %s
                """,
                (merchant_id,),
            )
            row = await cur.fetchone()
            if row is None:
                raise ResourceNotFoundError(f"Merchant not found: {merchant_id}")
            if row["tenant_id"] != tenant_id:
                raise ForbiddenTenantError("Cross-tenant merchant access denied")
            return MerchantRecord(**row)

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
        async with self._scoped_cursor(tenant_id=tenant_id) as cur:
            clauses = ["tenant_id = %s", "is_active = TRUE"]
            params: list[Any] = [tenant_id]
            if category:
                clauses.append("LOWER(category) = LOWER(%s)")
                params.append(category)
            if max_total_vnd is not None:
                clauses.append("(unit_price_vnd + fee_vnd) <= %s")
                params.append(max_total_vnd)
            if query and query.strip():
                clauses.append(
                    "(name ILIKE %s OR sku ILIKE %s OR description ILIKE %s OR public.unaccent(name) ILIKE public.unaccent(%s))"
                )
                pattern = f"%{query.strip()}%"
                params.extend([pattern, pattern, pattern, pattern])
            params.append(max(limit, 1))
            sql = f"""
                SELECT id, tenant_id, merchant_id, sku, name, category, description,
                       unit_price_vnd, fee_vnd, stock_qty, currency, source_uri, version,
                       is_active, metadata, updated_at
                FROM public.products
                WHERE {' AND '.join(clauses)}
                ORDER BY (unit_price_vnd + fee_vnd) ASC, sku ASC
                LIMIT %s
            """
            await cur.execute(sql, tuple(params))
            rows = await cur.fetchall()
            return [ProductRecord(**r) for r in rows]

    async def get_product(self, tenant_id: str, product_id_or_sku: str) -> ProductRecord:
        async with self._scoped_cursor(tenant_id=tenant_id) as cur:
            await cur.execute(
                """
                SELECT id, tenant_id, merchant_id, sku, name, category, description,
                       unit_price_vnd, fee_vnd, stock_qty, currency, source_uri, version,
                       is_active, metadata, updated_at
                FROM public.products
                WHERE tenant_id = %s AND (id = %s OR sku = %s)
                LIMIT 1
                """,
                (tenant_id, product_id_or_sku, product_id_or_sku),
            )
            row = await cur.fetchone()
            if row is None:
                raise ResourceNotFoundError(f"Product not found: {product_id_or_sku}")
            return ProductRecord(**row)

    async def create_quote(
        self,
        tenant_id: str,
        user_id: str,
        product_id_or_sku: str,
        *,
        quantity: int = 1,
        ttl_minutes: int = 30,
    ) -> QuoteRecord:
        if quantity < 1:
            raise ValueError("quantity must be >= 1")
        async with self._scoped_cursor(tenant_id, user_id) as cur:
            await self._assert_membership(cur, tenant_id, user_id)
            await cur.execute(
                """
                SELECT id, tenant_id, merchant_id, sku, unit_price_vnd, fee_vnd, stock_qty,
                       source_uri, version
                FROM public.products
                WHERE tenant_id = %s AND (id = %s OR sku = %s) AND is_active = TRUE
                LIMIT 1
                """,
                (tenant_id, product_id_or_sku, product_id_or_sku),
            )
            prod = await cur.fetchone()
            if prod is None:
                raise ResourceNotFoundError(f"Product not found: {product_id_or_sku}")
            if prod["stock_qty"] < quantity:
                raise VersionConflictError(
                    f"Insufficient stock for SKU {prod['sku']}",
                    details={"available_stock": prod["stock_qty"]},
                )
            total_vnd = validate_vnd(
                prod["unit_price_vnd"] * quantity + prod["fee_vnd"],
                field_name="total_vnd",
            )
            quote_id = f"quote-{uuid.uuid4().hex[:12]}"
            await cur.execute(
                """
                INSERT INTO public.quotes (
                    id, tenant_id, merchant_id, product_id, sku, quantity,
                    unit_price_vnd, fee_vnd, total_vnd, currency, quote_version,
                    source_type, source_uri, expires_at
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, 'VND', %s, 'merchant_catalog', %s,
                        NOW() + (%s || ' minutes')::interval)
                RETURNING id, tenant_id, merchant_id, product_id, sku, quantity,
                          unit_price_vnd, fee_vnd, total_vnd, currency, quote_version,
                          source_type, source_uri, expires_at, created_at
                """,
                (
                    quote_id,
                    tenant_id,
                    prod["merchant_id"],
                    prod["id"],
                    prod["sku"],
                    quantity,
                    prod["unit_price_vnd"],
                    prod["fee_vnd"],
                    total_vnd,
                    prod["version"],
                    prod["source_uri"],
                    str(max(ttl_minutes, 1)),
                ),
            )
            row = await cur.fetchone()
            assert row is not None
            return QuoteRecord(**row)

    async def get_quote(self, tenant_id: str, quote_id: str) -> QuoteRecord:
        async with self._scoped_cursor(tenant_id=tenant_id) as cur:
            await cur.execute(
                """
                SELECT id, tenant_id, merchant_id, product_id, sku, quantity,
                       unit_price_vnd, fee_vnd, total_vnd, currency, quote_version,
                       source_type, source_uri, expires_at, created_at
                FROM public.quotes
                WHERE id = %s AND tenant_id = %s
                """,
                (quote_id, tenant_id),
            )
            row = await cur.fetchone()
            if row is None:
                raise ResourceNotFoundError(f"Quote not found: {quote_id}")
            return QuoteRecord(**row)

    # ------------------------------------------------------------------
    # Orders
    # ------------------------------------------------------------------
    async def _load_order_items(
        self, cur: psycopg.AsyncCursor[dict[str, Any]], order_id: str
    ) -> list[OrderItemRecord]:
        await cur.execute(
            """
            SELECT product_id, sku, product_name, quantity, unit_price_vnd, line_total_vnd
            FROM public.order_items
            WHERE order_id = %s
            ORDER BY created_at ASC
            """,
            (order_id,),
        )
        return [OrderItemRecord(**r) for r in await cur.fetchall()]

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
        if not items:
            raise ValueError("Order must contain at least one item")
        async with self._scoped_cursor(tenant_id, user_id) as cur:
            await self._assert_membership(cur, tenant_id, user_id)
            req_hash, cached = await self._check_idempotency(
                cur,
                tenant_id,
                user_id,
                "orders:draft",
                idempotency_key,
                {
                    "merchant_id": merchant_id,
                    "quote_id": quote_id,
                    "items": [i.model_dump() for i in items],
                },
            )
            if cached is not None:
                return OrderRecord.model_validate(cached.response_body)

            await cur.execute(
                "SELECT id, tenant_id FROM public.merchants WHERE id = %s AND tenant_id = %s",
                (merchant_id, tenant_id),
            )
            if await cur.fetchone() is None:
                raise ResourceNotFoundError(f"Merchant not found: {merchant_id}")

            quote_version = 1
            quote_snapshot: dict[str, Any] = {}
            quote_row: dict[str, Any] | None = None
            if quote_id is not None:
                await cur.execute(
                    "SELECT * FROM public.quotes WHERE id = %s AND tenant_id = %s",
                    (quote_id, tenant_id),
                )
                quote_row = await cur.fetchone()
                if quote_row is None:
                    raise ResourceNotFoundError(f"Quote not found: {quote_id}")
                if quote_row["expires_at"] <= utc_now():
                    raise VersionConflictError("Quote has expired", details={"quote_id": quote_id})
                quote_version = quote_row["quote_version"]
                quote_snapshot = {
                    k: (v.isoformat() if isinstance(v, datetime) else v)
                    for k, v in quote_row.items()
                }

            order_items: list[OrderItemRecord] = []
            subtotal = 0
            fee_vnd = 0
            for idx, item_in in enumerate(items):
                await cur.execute(
                    """
                    SELECT id, merchant_id, sku, name, unit_price_vnd, fee_vnd, stock_qty, version
                    FROM public.products
                    WHERE tenant_id = %s AND (id = %s OR sku = %s) AND is_active = TRUE
                    LIMIT 1
                    """,
                    (tenant_id, item_in.product_id_or_sku, item_in.product_id_or_sku),
                )
                prod = await cur.fetchone()
                if prod is None:
                    raise ResourceNotFoundError(f"Product not found: {item_in.product_id_or_sku}")
                if prod["merchant_id"] != merchant_id:
                    raise ForbiddenTenantError("Product does not belong to target merchant")
                if idx == 0 and quote_row is not None and (
                    quote_row["product_id"] != prod["id"]
                    or quote_row["quantity"] != item_in.quantity
                    or quote_row["quote_version"] != prod["version"]
                    or quote_row["unit_price_vnd"] != prod["unit_price_vnd"]
                    or quote_row["fee_vnd"] != prod["fee_vnd"]
                ):
                    raise VersionConflictError(
                        "Quote does not match the current catalog; request a new quote",
                        details={"quote_id": quote_id},
                    )
                if prod["stock_qty"] < item_in.quantity:
                    raise VersionConflictError(f"Insufficient stock for {prod['sku']}")
                line_total = validate_vnd(
                    prod["unit_price_vnd"] * item_in.quantity, field_name="line_total_vnd"
                )
                subtotal = validate_vnd(subtotal + line_total, field_name="subtotal_vnd")
                if idx == 0:
                    fee_vnd = prod["fee_vnd"]
                order_items.append(
                    OrderItemRecord(
                        product_id=prod["id"],
                        sku=prod["sku"],
                        product_name=prod["name"],
                        quantity=item_in.quantity,
                        unit_price_vnd=prod["unit_price_vnd"],
                        line_total_vnd=line_total,
                    )
                )

            total = validate_vnd(subtotal + fee_vnd, field_name="total_vnd")
            order_id = f"ord-{uuid.uuid4().hex[:12]}"
            await cur.execute(
                """
                INSERT INTO public.orders (
                    id, tenant_id, buyer_user_id, merchant_id, quote_id, quote_version,
                    quote_snapshot, subtotal_vnd, fee_vnd, total_vnd, currency,
                    status, version, idempotency_key
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'VND', 'DRAFT', 1, %s)
                RETURNING id, tenant_id, buyer_user_id, merchant_id, quote_id, quote_version,
                          quote_snapshot, subtotal_vnd, fee_vnd, total_vnd, currency,
                          status, version, idempotency_key, created_at, updated_at
                """,
                (
                    order_id,
                    tenant_id,
                    user_id,
                    merchant_id,
                    quote_id,
                    quote_version,
                    Jsonb(quote_snapshot),
                    subtotal,
                    fee_vnd,
                    total,
                    idempotency_key,
                ),
            )
            order_row = await cur.fetchone()
            assert order_row is not None
            for oi in order_items:
                await cur.execute(
                    """
                    INSERT INTO public.order_items (
                        order_id, tenant_id, product_id, sku, product_name,
                        quantity, unit_price_vnd, line_total_vnd
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        order_id,
                        tenant_id,
                        oi.product_id,
                        oi.sku,
                        oi.product_name,
                        oi.quantity,
                        oi.unit_price_vnd,
                        oi.line_total_vnd,
                    ),
                )
            order = OrderRecord(**order_row, items=order_items)
            await self._save_idempotency(
                cur,
                tenant_id,
                user_id,
                "orders:draft",
                idempotency_key,
                req_hash,
                201,
                order.model_dump(mode="json"),
            )
            return order

    async def get_order(self, tenant_id: str, user_id: str, order_id: str) -> OrderRecord:
        async with self._scoped_cursor(tenant_id, user_id) as cur:
            await self._assert_membership(cur, tenant_id, user_id)
            await cur.execute(
                """
                SELECT id, tenant_id, buyer_user_id, merchant_id, quote_id, quote_version,
                       quote_snapshot, subtotal_vnd, fee_vnd, total_vnd, currency,
                       status, version, idempotency_key, created_at, updated_at
                FROM public.orders
                WHERE id = %s AND tenant_id = %s
                """,
                (order_id, tenant_id),
            )
            row = await cur.fetchone()
            if row is None:
                raise ResourceNotFoundError(f"Order not found: {order_id}")
            items = await self._load_order_items(cur, order_id)
            return OrderRecord(**row, items=items)

    async def list_orders(self, tenant_id: str, user_id: str) -> list[OrderRecord]:
        async with self._scoped_cursor(tenant_id, user_id) as cur:
            await self._assert_membership(cur, tenant_id, user_id)
            await cur.execute(
                """
                SELECT id, tenant_id, buyer_user_id, merchant_id, quote_id, quote_version,
                       quote_snapshot, subtotal_vnd, fee_vnd, total_vnd, currency,
                       status, version, idempotency_key, created_at, updated_at
                FROM public.orders
                WHERE tenant_id = %s
                ORDER BY created_at DESC
                """,
                (tenant_id,),
            )
            rows = await cur.fetchall()
            out: list[OrderRecord] = []
            for row in rows:
                items = await self._load_order_items(cur, row["id"])
                out.append(OrderRecord(**row, items=items))
            return out

    async def confirm_order(
        self,
        tenant_id: str,
        user_id: str,
        order_id: str,
        *,
        expected_version: int,
        idempotency_key: str | None = None,
    ) -> OrderRecord:
        async with self._scoped_cursor(tenant_id, user_id) as cur:
            await self._assert_membership(cur, tenant_id, user_id)
            req_hash, cached = await self._check_idempotency(
                cur,
                tenant_id,
                user_id,
                f"orders:confirm:{order_id}",
                idempotency_key,
                {"order_id": order_id, "expected_version": expected_version},
            )
            if cached is not None:
                return OrderRecord.model_validate(cached.response_body)

            await cur.execute(
                """
                SELECT o.id, o.status, o.version, o.quote_id, o.quote_version, m.owner_user_id
                FROM public.orders o
                INNER JOIN public.merchants m ON m.id = o.merchant_id
                WHERE o.id = %s AND o.tenant_id = %s
                """,
                (order_id, tenant_id),
            )
            meta = await cur.fetchone()
            if meta is None:
                raise ResourceNotFoundError(f"Order not found: {order_id}")
            if meta["owner_user_id"] != user_id:
                raise ForbiddenTenantError("Only the merchant owner may confirm an order draft")
            if meta["version"] != expected_version:
                raise VersionConflictError("Order version mismatch")
            if meta["status"] != "DRAFT":
                raise VersionConflictError(f"Order cannot be confirmed from status {meta['status']}")
            if meta["quote_id"] is not None:
                await cur.execute(
                    """
                    SELECT q.expires_at, q.quote_version,
                           q.unit_price_vnd AS quote_unit_price_vnd,
                           q.fee_vnd AS quote_fee_vnd,
                           p.version AS product_version,
                           p.unit_price_vnd AS product_unit_price_vnd,
                           p.fee_vnd AS product_fee_vnd
                    FROM public.quotes q
                    INNER JOIN public.products p
                      ON p.id = q.product_id AND p.tenant_id = q.tenant_id
                    WHERE q.id = %s AND q.tenant_id = %s
                    FOR UPDATE OF q, p
                    """,
                    (meta["quote_id"], tenant_id),
                )
                quote = await cur.fetchone()
                if (
                    quote is None
                    or quote["expires_at"] <= utc_now()
                    or quote["quote_version"] != quote["product_version"]
                    or meta["quote_version"] != quote["quote_version"]
                    or quote["quote_unit_price_vnd"] != quote["product_unit_price_vnd"]
                    or quote["quote_fee_vnd"] != quote["product_fee_vnd"]
                ):
                    raise VersionConflictError(
                        "Quote is stale; request a new quote",
                        details={"quote_id": meta["quote_id"]},
                    )

            await cur.execute(
                """
                UPDATE public.orders
                SET status = 'CONFIRMED', version = version + 1
                WHERE id = %s AND tenant_id = %s AND version = %s
                RETURNING id, tenant_id, buyer_user_id, merchant_id, quote_id, quote_version,
                          quote_snapshot, subtotal_vnd, fee_vnd, total_vnd, currency,
                          status, version, idempotency_key, created_at, updated_at
                """,
                (order_id, tenant_id, expected_version),
            )
            updated_row = await cur.fetchone()
            if updated_row is None:
                raise VersionConflictError("Order version conflict during confirmation")
            items = await self._load_order_items(cur, order_id)
            order = OrderRecord(**updated_row, items=items)
            await self._save_idempotency(
                cur,
                tenant_id,
                user_id,
                f"orders:confirm:{order_id}",
                idempotency_key,
                req_hash,
                200,
                order.model_dump(mode="json"),
            )
            return order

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
        async with self._scoped_cursor(tenant_id, user_id) as cur:
            await self._assert_membership(cur, tenant_id, user_id)
            req_hash, cached = await self._check_idempotency(
                cur,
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

            await cur.execute(
                """
                UPDATE public.orders
                SET status = %s, version = version + 1
                WHERE id = %s AND tenant_id = %s AND version = %s
                RETURNING id, tenant_id, buyer_user_id, merchant_id, quote_id, quote_version,
                          quote_snapshot, subtotal_vnd, fee_vnd, total_vnd, currency,
                          status, version, idempotency_key, created_at, updated_at
                """,
                (new_status, order_id, tenant_id, expected_version),
            )
            updated_row = await cur.fetchone()
            if updated_row is None:
                raise VersionConflictError("Order not found or version mismatch")
            items = await self._load_order_items(cur, order_id)
            order = OrderRecord(**updated_row, items=items)
            await self._save_idempotency(
                cur,
                tenant_id,
                user_id,
                f"orders:status:{order_id}",
                idempotency_key,
                req_hash,
                200,
                order.model_dump(mode="json"),
            )
            return order

    # ------------------------------------------------------------------
    # Tasks & Reminders
    # ------------------------------------------------------------------
    async def list_tasks(self, tenant_id: str, user_id: str) -> list[TaskRecord]:
        async with self._scoped_cursor(tenant_id, user_id) as cur:
            await self._assert_membership(cur, tenant_id, user_id)
            await cur.execute(
                """
                SELECT id, tenant_id, user_id, title, description, status, due_at,
                       timezone, source_order_id, version, idempotency_key, created_at, updated_at
                FROM public.tasks
                WHERE tenant_id = %s AND user_id = %s
                ORDER BY created_at DESC
                """,
                (tenant_id, user_id),
            )
            return [TaskRecord(**r) for r in await cur.fetchall()]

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
        async with self._scoped_cursor(tenant_id, user_id) as cur:
            await self._assert_membership(cur, tenant_id, user_id)
            req_hash, cached = await self._check_idempotency(
                cur,
                tenant_id,
                user_id,
                "tasks:draft",
                idempotency_key,
                {
                    "title": title,
                    "description": description,
                    "due_at": due_at.isoformat() if due_at else None,
                    "timezone": timezone,
                    "source_order_id": source_order_id,
                },
            )
            if cached is not None:
                return TaskRecord.model_validate(cached.response_body)

            task_id = f"task-{uuid.uuid4().hex[:12]}"
            await cur.execute(
                """
                INSERT INTO public.tasks (
                    id, tenant_id, user_id, title, description, status, due_at,
                    timezone, source_order_id, version, idempotency_key
                )
                VALUES (%s, %s, %s, %s, %s, 'DRAFT', %s, %s, %s, 1, %s)
                RETURNING id, tenant_id, user_id, title, description, status, due_at,
                          timezone, source_order_id, version, idempotency_key, created_at, updated_at
                """,
                (
                    task_id,
                    tenant_id,
                    user_id,
                    title,
                    description,
                    due_at,
                    timezone,
                    source_order_id,
                    idempotency_key,
                ),
            )
            row = await cur.fetchone()
            assert row is not None
            task = TaskRecord(**row)
            await self._save_idempotency(
                cur,
                tenant_id,
                user_id,
                "tasks:draft",
                idempotency_key,
                req_hash,
                201,
                task.model_dump(mode="json"),
            )
            return task

    async def confirm_task(
        self,
        tenant_id: str,
        user_id: str,
        task_id: str,
        *,
        expected_version: int,
        idempotency_key: str | None = None,
    ) -> TaskRecord:
        async with self._scoped_cursor(tenant_id, user_id) as cur:
            await self._assert_membership(cur, tenant_id, user_id)
            req_hash, cached = await self._check_idempotency(
                cur,
                tenant_id,
                user_id,
                f"tasks:confirm:{task_id}",
                idempotency_key,
                {"task_id": task_id, "expected_version": expected_version},
            )
            if cached is not None:
                return TaskRecord.model_validate(cached.response_body)

            await cur.execute(
                """
                UPDATE public.tasks
                SET status = 'CONFIRMED', version = version + 1
                WHERE id = %s AND tenant_id = %s AND user_id = %s
                  AND version = %s AND status = 'DRAFT'
                RETURNING id, tenant_id, user_id, title, description, status, due_at,
                          timezone, source_order_id, version, idempotency_key, created_at, updated_at
                """,
                (task_id, tenant_id, user_id, expected_version),
            )
            row = await cur.fetchone()
            if row is None:
                raise VersionConflictError("Task not found or version/status conflict")
            task = TaskRecord(**row)
            await self._save_idempotency(
                cur,
                tenant_id,
                user_id,
                f"tasks:confirm:{task_id}",
                idempotency_key,
                req_hash,
                200,
                task.model_dump(mode="json"),
            )
            return task

    async def list_reminders(self, tenant_id: str, user_id: str) -> list[ReminderRecord]:
        async with self._scoped_cursor(tenant_id, user_id) as cur:
            await self._assert_membership(cur, tenant_id, user_id)
            await cur.execute(
                """
                SELECT id, tenant_id, user_id, task_id, order_id, business_key,
                       title, remind_at, timezone, status, idempotency_key, created_at, updated_at
                FROM public.reminders
                WHERE tenant_id = %s AND user_id = %s
                ORDER BY remind_at ASC
                """,
                (tenant_id, user_id),
            )
            return [ReminderRecord(**r) for r in await cur.fetchall()]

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
        async with self._scoped_cursor(tenant_id, user_id) as cur:
            await self._assert_membership(cur, tenant_id, user_id)
            req_hash, cached = await self._check_idempotency(
                cur,
                tenant_id,
                user_id,
                "reminders:create",
                idempotency_key,
                {
                    "title": title,
                    "remind_at": remind_at.isoformat(),
                    "timezone": timezone,
                    "task_id": task_id,
                    "order_id": order_id,
                    "business_key": business_key,
                },
            )
            if cached is not None:
                return ReminderRecord.model_validate(cached.response_body)

            if business_key:
                await cur.execute(
                    """
                    SELECT id, tenant_id, user_id, task_id, order_id, business_key,
                           title, remind_at, timezone, status, idempotency_key, created_at, updated_at
                    FROM public.reminders
                    WHERE tenant_id = %s AND user_id = %s AND business_key = %s
                    """,
                    (tenant_id, user_id, business_key),
                )
                existing = await cur.fetchone()
                if existing is not None:
                    rem = ReminderRecord(**existing)
                    await self._save_idempotency(
                        cur,
                        tenant_id,
                        user_id,
                        "reminders:create",
                        idempotency_key,
                        req_hash,
                        200,
                        rem.model_dump(mode="json"),
                    )
                    return rem

            rem_id = f"rem-{uuid.uuid4().hex[:12]}"
            await cur.execute(
                """
                INSERT INTO public.reminders (
                    id, tenant_id, user_id, task_id, order_id, business_key,
                    title, remind_at, timezone, status, idempotency_key
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, 'SCHEDULED', %s)
                RETURNING id, tenant_id, user_id, task_id, order_id, business_key,
                          title, remind_at, timezone, status, idempotency_key, created_at, updated_at
                """,
                (
                    rem_id,
                    tenant_id,
                    user_id,
                    task_id,
                    order_id,
                    business_key,
                    title,
                    remind_at,
                    timezone,
                    idempotency_key,
                ),
            )
            row = await cur.fetchone()
            assert row is not None
            rem = ReminderRecord(**row)
            await self._save_idempotency(
                cur,
                tenant_id,
                user_id,
                "reminders:create",
                idempotency_key,
                req_hash,
                201,
                rem.model_dump(mode="json"),
            )
            return rem

    # ------------------------------------------------------------------
    # Finance Summary (Reads M2 View Contract against M3 0100+ tables)
    # ------------------------------------------------------------------
    async def get_finance_summary(
        self, tenant_id: str, user_id: str, *, month_key: str | None = None
    ) -> FinanceSummaryRecord:
        target_month = month_key or "2026-11"
        async with self._scoped_cursor(tenant_id, user_id) as cur:
            await self._assert_membership(cur, tenant_id, user_id)
            await cur.execute(
                """
                SELECT tenant_id, user_id, month_key, budget_vnd, spent_vnd,
                       reserved_vnd, available_vnd, per_tx_cap_vnd, currency, data_timestamp
                FROM public.v_m2_finance_summary
                WHERE tenant_id = %s AND user_id = %s AND month_key = %s
                LIMIT 1
                """,
                (tenant_id, user_id, target_month),
            )
            row = await cur.fetchone()
            if row is None:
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
            entries = await self.list_ledger_entries(tenant_id, user_id, month_key=target_month)
            breakdown: dict[str, int] = {}
            for e in entries:
                if e.status == "POSTED":
                    breakdown[e.category] = breakdown.get(e.category, 0) + e.amount_vnd
            return FinanceSummaryRecord(
                tenant_id=row["tenant_id"],
                user_id=row["user_id"],
                month_key=row["month_key"],
                budget_vnd=row["budget_vnd"],
                spent_vnd=row["spent_vnd"],
                reserved_vnd=row["reserved_vnd"],
                available_vnd=row["available_vnd"],
                per_tx_cap_vnd=row["per_tx_cap_vnd"],
                currency=row["currency"],
                category_breakdown=breakdown,
                data_timestamp=row["data_timestamp"],
                is_empty=False,
            )

    async def list_ledger_entries(
        self, tenant_id: str, user_id: str, *, month_key: str | None = None
    ) -> list[LedgerEntryRecord]:
        async with self._scoped_cursor(tenant_id, user_id) as cur:
            await self._assert_membership(cur, tenant_id, user_id)
            await cur.execute("SELECT to_regclass('public.ledger_entries') AS tbl")
            reg = await cur.fetchone()
            if reg is None or reg["tbl"] is None:
                return []
            if month_key:
                await cur.execute(
                    """
                    SELECT id::text, tenant_id, user_id, month_key, category,
                           coalesce(description, '') AS description, amount_vnd,
                           currency, payment_id, order_id, status, occurred_at
                    FROM public.ledger_entries
                    WHERE tenant_id = %s AND user_id = %s AND month_key = %s
                    ORDER BY occurred_at DESC
                    """,
                    (tenant_id, user_id, month_key),
                )
            else:
                await cur.execute(
                    """
                    SELECT id::text, tenant_id, user_id, month_key, category,
                           coalesce(description, '') AS description, amount_vnd,
                           currency, payment_id, order_id, status, occurred_at
                    FROM public.ledger_entries
                    WHERE tenant_id = %s AND user_id = %s
                    ORDER BY occurred_at DESC
                    """,
                    (tenant_id, user_id),
                )
            return [LedgerEntryRecord(**r) for r in await cur.fetchall()]

    # ------------------------------------------------------------------
    # Knowledge Documents & Hybrid Search (SECURITY INVOKER SQL RPC)
    # ------------------------------------------------------------------
    async def _upsert_knowledge_document(
        self,
        cur: psycopg.AsyncCursor[dict[str, Any]],
        doc: KnowledgeDocumentRecord,
    ) -> KnowledgeDocumentRecord:
        await cur.execute(
            """
            INSERT INTO public.knowledge_documents (
                id, tenant_id, owner_id, namespace, visibility, source_uri,
                source_type, trust_class, title, locale, content_hash,
                version, is_latest, status, corpus_source, metadata
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (id) DO UPDATE SET
                title = EXCLUDED.title,
                content_hash = EXCLUDED.content_hash,
                version = EXCLUDED.version,
                is_latest = EXCLUDED.is_latest,
                status = EXCLUDED.status,
                metadata = EXCLUDED.metadata
            RETURNING id, tenant_id, owner_id, namespace, visibility, source_uri,
                      source_type, trust_class, title, locale, content_hash,
                      version, is_latest, status, corpus_source, metadata,
                      created_at, updated_at, deleted_at
            """,
            (
                doc.id,
                doc.tenant_id,
                doc.owner_id,
                doc.namespace,
                doc.visibility,
                doc.source_uri,
                doc.source_type,
                doc.trust_class,
                doc.title,
                doc.locale,
                doc.content_hash,
                doc.version,
                doc.is_latest,
                doc.status,
                doc.corpus_source,
                Jsonb(doc.metadata),
            ),
        )
        row = await cur.fetchone()
        assert row is not None
        return KnowledgeDocumentRecord(**row)

    async def _upsert_knowledge_chunks(
        self,
        cur: psycopg.AsyncCursor[dict[str, Any]],
        tenant_id: str,
        owner_id: str,
        doc_id: str,
        chunks: list[KnowledgeChunkRecord],
    ) -> int:
        count = 0
        for c in chunks:
            if c.document_id != doc_id or c.tenant_id != tenant_id or c.owner_id != owner_id:
                raise ForbiddenTenantError("Chunk document/tenant/owner mismatch")
            await cur.execute(
                """
                INSERT INTO public.knowledge_chunks (
                    id, document_id, tenant_id, owner_id, visibility, chunk_index,
                    section, page, char_start, char_end, content, content_hash,
                    version, is_latest, embedding, embedding_model, embedding_dim, metadata
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::vector, %s, %s, %s)
                ON CONFLICT (document_id, chunk_index, version) DO UPDATE SET
                    content = EXCLUDED.content,
                    content_hash = EXCLUDED.content_hash,
                    is_latest = EXCLUDED.is_latest,
                    embedding = EXCLUDED.embedding,
                    metadata = EXCLUDED.metadata
                """,
                (
                    c.id,
                    c.document_id,
                    c.tenant_id,
                    c.owner_id,
                    c.visibility,
                    c.chunk_index,
                    c.section,
                    c.page,
                    c.char_start,
                    c.char_end,
                    c.content,
                    c.content_hash,
                    c.version,
                    c.is_latest,
                    _format_pgvector(c.embedding),
                    c.embedding_model,
                    c.embedding_dim,
                    Jsonb(c.metadata),
                ),
            )
            count += 1
        return count

    async def publish_knowledge_version(
        self,
        tenant_id: str,
        owner_id: str,
        superseded_doc_ids: list[str],
        doc: KnowledgeDocumentRecord,
        chunks: list[KnowledgeChunkRecord],
    ) -> int:
        if doc.tenant_id != tenant_id or doc.owner_id != owner_id:
            raise ForbiddenTenantError("Document tenant/owner mismatch")
        async with self._scoped_cursor(tenant_id, owner_id) as cur:
            await self._assert_membership(cur, tenant_id, owner_id)
            if superseded_doc_ids:
                await cur.execute(
                    """
                    UPDATE public.knowledge_documents
                    SET is_latest = FALSE
                    WHERE id = ANY(%s) AND tenant_id = %s AND owner_id = %s AND is_latest
                    """,
                    (superseded_doc_ids, tenant_id, owner_id),
                )
            await self._upsert_knowledge_document(cur, doc)
            return await self._upsert_knowledge_chunks(
                cur, tenant_id, owner_id, doc.id, chunks
            )

    async def upsert_knowledge_document(
        self, tenant_id: str, owner_id: str, doc: KnowledgeDocumentRecord
    ) -> KnowledgeDocumentRecord:
        if doc.tenant_id != tenant_id or doc.owner_id != owner_id:
            raise ForbiddenTenantError("Document tenant/owner mismatch")
        async with self._scoped_cursor(tenant_id, owner_id) as cur:
            await self._assert_membership(cur, tenant_id, owner_id)
            return await self._upsert_knowledge_document(cur, doc)

    async def get_knowledge_document(
        self, tenant_id: str, user_id: str, doc_id: str
    ) -> KnowledgeDocumentRecord:
        async with self._scoped_cursor(tenant_id, user_id) as cur:
            await self._assert_membership(cur, tenant_id, user_id)
            await cur.execute(
                """
                SELECT id, tenant_id, owner_id, namespace, visibility, source_uri,
                       source_type, trust_class, title, locale, content_hash,
                       version, is_latest, status, corpus_source, metadata,
                       created_at, updated_at, deleted_at
                FROM public.knowledge_documents
                WHERE id = %s
                  AND deleted_at IS NULL
                  AND status = 'active'
                  AND (
                      visibility = 'public'
                      OR (
                          tenant_id = %s
                          AND (visibility = 'tenant' OR (visibility = 'private' AND owner_id = %s))
                      )
                  )
                """,
                (doc_id, tenant_id, user_id),
            )
            row = await cur.fetchone()
            if row is None:
                raise ResourceNotFoundError(f"Knowledge document not found: {doc_id}")
            return KnowledgeDocumentRecord(**row)

    async def list_knowledge_documents(
        self, tenant_id: str, user_id: str, *, namespace: str | None = None
    ) -> list[KnowledgeDocumentRecord]:
        async with self._scoped_cursor(tenant_id, user_id) as cur:
            await self._assert_membership(cur, tenant_id, user_id)
            params: list[Any] = [tenant_id, user_id]
            ns_clause = ""
            if namespace is not None:
                ns_clause = "AND namespace = %s"
                params.append(namespace)
            await cur.execute(
                f"""
                SELECT id, tenant_id, owner_id, namespace, visibility, source_uri,
                       source_type, trust_class, title, locale, content_hash,
                       version, is_latest, status, corpus_source, metadata,
                       created_at, updated_at, deleted_at
                FROM public.knowledge_documents
                WHERE deleted_at IS NULL
                  AND status = 'active'
                  AND (
                      visibility = 'public'
                      OR (
                          tenant_id = %s
                          AND (visibility = 'tenant' OR (visibility = 'private' AND owner_id = %s))
                      )
                  )
                  {ns_clause}
                ORDER BY updated_at DESC
                """,
                tuple(params),
            )
            return [KnowledgeDocumentRecord(**r) for r in await cur.fetchall()]

    async def delete_knowledge_document(
        self, tenant_id: str, user_id: str, doc_id: str
    ) -> bool:
        async with self._scoped_cursor(tenant_id, user_id) as cur:
            await self._assert_membership(cur, tenant_id, user_id)
            await cur.execute(
                """
                UPDATE public.knowledge_documents
                SET status = 'deleted', is_latest = FALSE, deleted_at = NOW()
                WHERE id = %s AND tenant_id = %s AND owner_id = %s AND deleted_at IS NULL
                RETURNING id
                """,
                (doc_id, tenant_id, user_id),
            )
            if await cur.fetchone() is None:
                raise ResourceNotFoundError(f"Knowledge document not found or forbidden: {doc_id}")
            await cur.execute("DELETE FROM public.knowledge_chunks WHERE document_id = %s", (doc_id,))
            return True

    async def upsert_knowledge_chunks(
        self,
        tenant_id: str,
        owner_id: str,
        doc_id: str,
        chunks: list[KnowledgeChunkRecord],
    ) -> int:
        async with self._scoped_cursor(tenant_id, owner_id) as cur:
            await self._assert_membership(cur, tenant_id, owner_id)
            return await self._upsert_knowledge_chunks(
                cur, tenant_id, owner_id, doc_id, chunks
            )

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
        async with self._scoped_cursor(tenant_id, user_id) as cur:
            await self._assert_membership(cur, tenant_id, user_id)
            emb_param = (
                None
                if sparse_only
                else _format_pgvector(query_embedding) if query_embedding is not None else None
            )
            await cur.execute(
                """
                SELECT chunk_id, document_id, tenant_id, owner_id, namespace, visibility,
                       title, source_uri, source_type, trust_class, section, page,
                       char_start, char_end, version, content, updated_at,
                       dense_score, sparse_score, rrf_score
                FROM public.match_knowledge_chunks_hybrid_revision(
                    %s, %s::vector, %s, %s, %s::text[], %s, %s, %s, 60, %s, %s
                )
                """,
                (
                    query_text,
                    emb_param,
                    tenant_id,
                    user_id,
                    namespaces,
                    include_public,
                    dense_top_k,
                    sparse_top_k,
                    limit,
                    embedding_revision,
                ),
            )
            return [KnowledgeSearchHit(**r) for r in await cur.fetchall()]

    # ------------------------------------------------------------------
    # User Memories
    # ------------------------------------------------------------------
    async def list_memories(
        self, tenant_id: str, user_id: str, *, scope: str | None = None
    ) -> list[UserMemoryRecord]:
        async with self._scoped_cursor(tenant_id, user_id) as cur:
            await self._assert_membership(cur, tenant_id, user_id)
            params: list[Any] = [tenant_id, user_id]
            scope_clause = ""
            if scope is not None:
                scope_clause = "AND scope = %s"
                params.append(scope)
            await cur.execute(
                f"""
                SELECT id, tenant_id, user_id, scope, memory_key, memory_value, provenance,
                       consent_recorded_at, expires_at, deleted_at, created_at, updated_at
                FROM public.user_memories
                WHERE tenant_id = %s AND user_id = %s
                  AND deleted_at IS NULL
                  AND (expires_at IS NULL OR expires_at > NOW())
                  {scope_clause}
                ORDER BY updated_at DESC
                """,
                tuple(params),
            )
            return [UserMemoryRecord(**r) for r in await cur.fetchall()]

    async def upsert_memory(
        self, tenant_id: str, user_id: str, memory: UserMemoryRecord
    ) -> UserMemoryRecord:
        if memory.tenant_id != tenant_id or memory.user_id != user_id:
            raise ForbiddenTenantError("Memory tenant/user mismatch")
        async with self._scoped_cursor(tenant_id, user_id) as cur:
            await self._assert_membership(cur, tenant_id, user_id)
            await cur.execute(
                """
                INSERT INTO public.user_memories (
                    id, tenant_id, user_id, scope, memory_key, memory_value,
                    provenance, consent_recorded_at, expires_at
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (id) DO UPDATE SET
                    memory_value = EXCLUDED.memory_value,
                    provenance = EXCLUDED.provenance,
                    expires_at = EXCLUDED.expires_at,
                    deleted_at = NULL
                RETURNING id, tenant_id, user_id, scope, memory_key, memory_value, provenance,
                          consent_recorded_at, expires_at, deleted_at, created_at, updated_at
                """,
                (
                    memory.id,
                    memory.tenant_id,
                    memory.user_id,
                    memory.scope,
                    memory.memory_key,
                    Jsonb(memory.memory_value),
                    memory.provenance,
                    memory.consent_recorded_at,
                    memory.expires_at,
                ),
            )
            row = await cur.fetchone()
            assert row is not None
            return UserMemoryRecord(**row)

    async def delete_memory(
        self, tenant_id: str, user_id: str, *, memory_id: str | None = None
    ) -> int:
        async with self._scoped_cursor(tenant_id, user_id) as cur:
            await self._assert_membership(cur, tenant_id, user_id)
            if memory_id is not None:
                await cur.execute(
                    """
                    UPDATE public.user_memories
                    SET deleted_at = NOW()
                    WHERE id = %s AND tenant_id = %s AND user_id = %s AND deleted_at IS NULL
                    """,
                    (memory_id, tenant_id, user_id),
                )
                if cur.rowcount == 0:
                    raise ResourceNotFoundError(f"Memory not found: {memory_id}")
                return cur.rowcount
            await cur.execute(
                """
                UPDATE public.user_memories
                SET deleted_at = NOW()
                WHERE tenant_id = %s AND user_id = %s AND deleted_at IS NULL
                """,
                (tenant_id, user_id),
            )
            return cur.rowcount

    # ------------------------------------------------------------------
    # Media Assets & Extracted Fields
    # ------------------------------------------------------------------
    async def create_media_asset(
        self,
        tenant_id: str,
        user_id: str,
        asset: MediaAssetRecord,
        *,
        extracted_fields: list[ExtractedFieldRecord] | None = None,
    ) -> MediaAssetRecord:
        if asset.tenant_id != tenant_id or asset.user_id != user_id:
            raise ForbiddenTenantError("Media asset tenant/user mismatch")
        async with self._scoped_cursor(tenant_id, user_id) as cur:
            await self._assert_membership(cur, tenant_id, user_id)
            await cur.execute(
                """
                INSERT INTO public.media_assets (
                    id, tenant_id, user_id, media_type, mime_type, storage_path,
                    byte_size, duration_seconds, sha256_hash, consent_recorded_at, expires_at
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING id, tenant_id, user_id, media_type, mime_type, storage_path,
                          byte_size, duration_seconds, sha256_hash, consent_recorded_at,
                          expires_at, deleted_at, created_at
                """,
                (
                    asset.id,
                    asset.tenant_id,
                    asset.user_id,
                    asset.media_type,
                    asset.mime_type,
                    asset.storage_path,
                    asset.byte_size,
                    asset.duration_seconds,
                    asset.sha256_hash,
                    asset.consent_recorded_at,
                    asset.expires_at,
                ),
            )
            row = await cur.fetchone()
            assert row is not None
            for ef in extracted_fields or []:
                await cur.execute(
                    """
                    INSERT INTO public.extracted_fields (
                        media_id, tenant_id, user_id, field_name, field_value,
                        amount_vnd, confidence, provenance, user_corrected_value, reviewed_at
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        asset.id,
                        tenant_id,
                        user_id,
                        ef.field_name,
                        ef.field_value,
                        ef.amount_vnd,
                        ef.confidence,
                        ef.provenance,
                        ef.user_corrected_value,
                        ef.reviewed_at,
                    ),
                )
            return MediaAssetRecord(**row)

    async def get_media_asset(
        self, tenant_id: str, user_id: str, media_id: str
    ) -> MediaAssetRecord:
        async with self._scoped_cursor(tenant_id, user_id) as cur:
            await self._assert_membership(cur, tenant_id, user_id)
            await cur.execute(
                """
                SELECT id, tenant_id, user_id, media_type, mime_type, storage_path,
                       byte_size, duration_seconds, sha256_hash, consent_recorded_at,
                       expires_at, deleted_at, created_at
                FROM public.media_assets
                WHERE id = %s
                """,
                (media_id,),
            )
            row = await cur.fetchone()
            if row is None:
                raise ResourceNotFoundError(f"Media asset not found: {media_id}")
            if row["tenant_id"] != tenant_id or row["user_id"] != user_id:
                raise ForbiddenTenantError("Not authorized to access media asset")
            if row["deleted_at"] is not None or utc_now() >= row["expires_at"]:
                raise ExpiredMediaError("Media asset has expired or been deleted")
            return MediaAssetRecord(**row)

    async def delete_media_asset(
        self, tenant_id: str, user_id: str, media_id: str
    ) -> bool:
        async with self._scoped_cursor(tenant_id, user_id) as cur:
            await self._assert_membership(cur, tenant_id, user_id)
            await cur.execute(
                "SELECT public.tp_delete_owned_media(%s) AS deleted",
                (media_id,),
            )
            row = await cur.fetchone()
            if row is None or not row["deleted"]:
                raise ResourceNotFoundError(f"Media asset not found: {media_id}")
            return True

    async def purge_expired_media(self, *, now: datetime | None = None) -> int:
        if self.media_storage is not None:
            async with self._scoped_cursor() as cur:
                count = 0
                while True:
                    await cur.execute("SELECT id, storage_path FROM public.tp_expired_media_blobs()")
                    rows = await cur.fetchall()
                    for row in rows:
                        await self.media_storage.delete(row["storage_path"])
                        await cur.execute("SELECT public.tp_ack_media_blob_deleted(%s)", (row["id"],))
                    count += len(rows)
                    if len(rows) < 100:
                        return count
        ref = now or utc_now()
        async with self._scoped_cursor() as cur:
            await cur.execute(
                """
                UPDATE public.media_assets
                SET deleted_at = %s
                WHERE deleted_at IS NULL AND expires_at <= %s
                """,
                (ref, ref),
            )
            return cur.rowcount

    async def list_extracted_fields(
        self, tenant_id: str, user_id: str, media_id: str
    ) -> list[ExtractedFieldRecord]:
        await self.get_media_asset(tenant_id, user_id, media_id)
        async with self._scoped_cursor(tenant_id, user_id) as cur:
            await cur.execute(
                """
                SELECT field_name, field_value, amount_vnd, confidence, provenance,
                       user_corrected_value, reviewed_at
                FROM public.extracted_fields
                WHERE media_id = %s AND tenant_id = %s AND user_id = %s
                ORDER BY created_at ASC
                """,
                (media_id, tenant_id, user_id),
            )
            return [ExtractedFieldRecord(**r) for r in await cur.fetchall()]

    async def update_extracted_field(
        self,
        tenant_id: str,
        user_id: str,
        media_id: str,
        *,
        field_name: str,
        corrected_value: str,
    ) -> ExtractedFieldRecord:
        await self.get_media_asset(tenant_id, user_id, media_id)
        async with self._scoped_cursor(tenant_id, user_id) as cur:
            await cur.execute(
                """
                UPDATE public.extracted_fields
                SET user_corrected_value = %s, reviewed_at = NOW()
                WHERE media_id = %s AND tenant_id = %s AND user_id = %s AND field_name = %s
                RETURNING field_name, field_value, amount_vnd, confidence, provenance,
                          user_corrected_value, reviewed_at
                """,
                (corrected_value, media_id, tenant_id, user_id, field_name),
            )
            row = await cur.fetchone()
            if row is None:
                raise ResourceNotFoundError(f"Extracted field {field_name!r} not found")
            return ExtractedFieldRecord(**row)

    # ------------------------------------------------------------------
    # Idempotency Records
    # ------------------------------------------------------------------
    async def get_idempotency_record(
        self, tenant_id: str, user_id: str, scope: str, idempotency_key: str
    ) -> IdempotencyRecord | None:
        async with self._scoped_cursor(tenant_id, user_id) as cur:
            await self._assert_membership(cur, tenant_id, user_id)
            await cur.execute(
                """
                SELECT tenant_id, user_id, scope, idempotency_key, request_hash,
                       response_status, response_body, created_at, expires_at
                FROM public.idempotency_records
                WHERE tenant_id = %s AND user_id = %s AND scope = %s
                  AND idempotency_key = %s AND expires_at > NOW()
                """,
                (tenant_id, user_id, scope, idempotency_key),
            )
            row = await cur.fetchone()
            return IdempotencyRecord(**row) if row is not None else None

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
        async with self._scoped_cursor(tenant_id, user_id) as cur:
            await self._assert_membership(cur, tenant_id, user_id)
            existing = await self.get_idempotency_record(
                tenant_id, user_id, scope, idempotency_key
            )
            if existing is not None:
                if existing.request_hash != request_hash:
                    raise IdempotencyConflictError(
                        "Idempotency-Key reused with different request payload"
                    )
                return existing
            expires_at = utc_now() + timedelta(seconds=max(ttl_seconds, 1))
            await cur.execute(
                """
                INSERT INTO public.idempotency_records (
                    tenant_id, user_id, scope, idempotency_key, request_hash,
                    response_status, response_body, expires_at
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING tenant_id, user_id, scope, idempotency_key, request_hash,
                          response_status, response_body, created_at, expires_at
                """,
                (
                    tenant_id,
                    user_id,
                    scope,
                    idempotency_key,
                    request_hash,
                    response_status,
                    Jsonb(response_body),
                    expires_at,
                ),
            )
            row = await cur.fetchone()
            assert row is not None
            return IdempotencyRecord(**row)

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
        async with self._scoped_cursor(tenant_id, user_id) as cur:
            await self._assert_membership(cur, tenant_id, user_id)
            await cur.execute(
                """
                INSERT INTO public.agent_runs (
                    request_id, tenant_id, user_id, session_id, thread_id, status, intents
                )
                VALUES (%s, %s, %s, %s, %s, 'queued', %s)
                RETURNING id::text, request_id, tenant_id, user_id, session_id, thread_id,
                          status, intents, last_event_seq, error_code, error_message,
                          started_at, completed_at
                """,
                (request_id, tenant_id, user_id, session_id, thread_id, Jsonb(intents or [])),
            )
            row = await cur.fetchone()
            assert row is not None
            return AgentRunRecord(**row)

    async def get_run(self, tenant_id: str, user_id: str, run_id: str) -> AgentRunRecord:
        async with self._scoped_cursor(tenant_id, user_id) as cur:
            await self._assert_membership(cur, tenant_id, user_id)
            await cur.execute(
                """
                SELECT id::text, request_id, tenant_id, user_id, session_id, thread_id,
                       status, intents, last_event_seq, error_code, error_message,
                       started_at, completed_at
                FROM public.agent_runs
                WHERE id::text = %s AND tenant_id = %s AND user_id = %s
                """,
                (run_id, tenant_id, user_id),
            )
            row = await cur.fetchone()
            if row is None:
                raise ResourceNotFoundError(f"Agent run not found: {run_id}")
            return AgentRunRecord(**row)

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
        async with self._scoped_cursor(tenant_id, user_id) as cur:
            await self._assert_membership(cur, tenant_id, user_id)
            await cur.execute(
                """
                UPDATE public.agent_runs
                SET status = %s,
                    last_event_seq = COALESCE(%s, last_event_seq),
                    error_code = COALESCE(%s, error_code),
                    error_message = COALESCE(%s, error_message),
                    completed_at = CASE
                        WHEN %s IN ('completed', 'failed', 'cancelled', 'degraded') THEN NOW()
                        ELSE completed_at
                    END
                WHERE id::text = %s AND tenant_id = %s AND user_id = %s
                RETURNING id::text, request_id, tenant_id, user_id, session_id, thread_id,
                          status, intents, last_event_seq, error_code, error_message,
                          started_at, completed_at
                """,
                (
                    status,
                    last_event_seq,
                    error_code,
                    error_message,
                    status,
                    run_id,
                    tenant_id,
                    user_id,
                ),
            )
            row = await cur.fetchone()
            if row is None:
                raise ResourceNotFoundError(f"Agent run not found: {run_id}")
            return AgentRunRecord(**row)

    async def upsert_step(
        self, tenant_id: str, user_id: str, step: AgentStepRecord
    ) -> AgentStepRecord:
        if step.tenant_id != tenant_id or step.user_id != user_id:
            raise ForbiddenTenantError("Step tenant/user mismatch")
        async with self._scoped_cursor(tenant_id, user_id) as cur:
            await self._assert_membership(cur, tenant_id, user_id)
            await cur.execute(
                """
                INSERT INTO public.agent_steps (
                    run_id, tenant_id, user_id, step_id, agent_id, status,
                    task_id, context_id, latency_ms, token_usage, safe_trace_ref, result_summary
                )
                VALUES (%s::uuid, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (run_id, step_id) DO UPDATE SET
                    status = EXCLUDED.status,
                    task_id = EXCLUDED.task_id,
                    context_id = EXCLUDED.context_id,
                    latency_ms = EXCLUDED.latency_ms,
                    token_usage = EXCLUDED.token_usage,
                    safe_trace_ref = EXCLUDED.safe_trace_ref,
                    result_summary = EXCLUDED.result_summary
                RETURNING run_id::text, tenant_id, user_id, step_id, agent_id, status,
                          task_id, context_id, latency_ms, token_usage, safe_trace_ref, result_summary
                """,
                (
                    step.run_id,
                    step.tenant_id,
                    step.user_id,
                    step.step_id,
                    step.agent_id,
                    step.status,
                    step.task_id,
                    step.context_id,
                    step.latency_ms,
                    Jsonb(step.token_usage),
                    step.safe_trace_ref,
                    Jsonb(step.result_summary),
                ),
            )
            row = await cur.fetchone()
            assert row is not None
            return AgentStepRecord(**row)

    async def list_steps(
        self, tenant_id: str, user_id: str, run_id: str
    ) -> list[AgentStepRecord]:
        async with self._scoped_cursor(tenant_id, user_id) as cur:
            await self._assert_membership(cur, tenant_id, user_id)
            await cur.execute(
                """
                SELECT run_id::text, tenant_id, user_id, step_id, agent_id, status,
                       task_id, context_id, latency_ms, token_usage, safe_trace_ref, result_summary
                FROM public.agent_steps
                WHERE run_id::text = %s AND tenant_id = %s AND user_id = %s
                ORDER BY created_at ASC
                """,
                (run_id, tenant_id, user_id),
            )
            return [AgentStepRecord(**r) for r in await cur.fetchall()]
