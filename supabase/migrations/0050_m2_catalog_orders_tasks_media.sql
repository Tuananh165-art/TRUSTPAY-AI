-- ============================================================================
-- Migration: 0050_m2_catalog_orders_tasks_media.sql
-- Owner:     M2 / Storage Lead (db-storage-lead / A03)
-- Scope:     Merchants, Products, Quotes, Orders, Order Items, Tasks,
--            Reminders, Media Assets, Extracted Fields, Idempotency Records
-- Range:     0050-0099 (M2)
-- ============================================================================

-- ----------------------------------------------------------------------------
-- 1. merchants
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.merchants (
    id                  TEXT PRIMARY KEY,
    tenant_id           TEXT NOT NULL REFERENCES public.tenants(id) ON DELETE CASCADE,
    owner_user_id       TEXT NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
    display_name        TEXT NOT NULL,
    masked_account_ref  TEXT NOT NULL,
    status              TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'suspended')),
    verified            BOOLEAN NOT NULL DEFAULT TRUE,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_merchants_tenant
    ON public.merchants (tenant_id, status);

CREATE TRIGGER trg_merchants_updated_at
    BEFORE UPDATE ON public.merchants
    FOR EACH ROW EXECUTE FUNCTION public.tp_touch_updated_at();

-- ----------------------------------------------------------------------------
-- 2. products (integer VND BIGINT with CHECK >= 0)
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.products (
    id              TEXT PRIMARY KEY,
    tenant_id       TEXT NOT NULL REFERENCES public.tenants(id) ON DELETE CASCADE,
    merchant_id     TEXT NOT NULL REFERENCES public.merchants(id) ON DELETE CASCADE,
    sku             TEXT NOT NULL,
    name            TEXT NOT NULL,
    category        TEXT NOT NULL,
    description     TEXT NOT NULL DEFAULT '',
    unit_price_vnd  BIGINT NOT NULL CHECK (unit_price_vnd >= 0),
    fee_vnd         BIGINT NOT NULL DEFAULT 0 CHECK (fee_vnd >= 0),
    stock_qty       INTEGER NOT NULL DEFAULT 0 CHECK (stock_qty >= 0),
    currency        TEXT NOT NULL DEFAULT 'VND' CHECK (currency = 'VND'),
    source_uri      TEXT NOT NULL,
    version         INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1),
    is_active       BOOLEAN NOT NULL DEFAULT TRUE,
    metadata        JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (tenant_id, merchant_id, sku)
);

CREATE INDEX IF NOT EXISTS idx_products_tenant_active
    ON public.products (tenant_id, is_active, category);

CREATE TRIGGER trg_products_updated_at
    BEFORE UPDATE ON public.products
    FOR EACH ROW EXECUTE FUNCTION public.tp_touch_updated_at();

-- ----------------------------------------------------------------------------
-- 3. quotes (immutable server-computed snapshot with expiry)
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.quotes (
    id              TEXT PRIMARY KEY,
    tenant_id       TEXT NOT NULL REFERENCES public.tenants(id) ON DELETE CASCADE,
    merchant_id     TEXT NOT NULL REFERENCES public.merchants(id) ON DELETE CASCADE,
    product_id      TEXT NOT NULL REFERENCES public.products(id) ON DELETE CASCADE,
    sku             TEXT NOT NULL,
    quantity        INTEGER NOT NULL DEFAULT 1 CHECK (quantity >= 1),
    unit_price_vnd  BIGINT NOT NULL CHECK (unit_price_vnd >= 0),
    fee_vnd         BIGINT NOT NULL DEFAULT 0 CHECK (fee_vnd >= 0),
    total_vnd       BIGINT NOT NULL CHECK (total_vnd = unit_price_vnd * quantity + fee_vnd AND total_vnd >= 0),
    currency        TEXT NOT NULL DEFAULT 'VND' CHECK (currency = 'VND'),
    quote_version   INTEGER NOT NULL DEFAULT 1 CHECK (quote_version >= 1),
    source_type     TEXT NOT NULL DEFAULT 'merchant_catalog',
    source_uri      TEXT NOT NULL,
    expires_at      TIMESTAMPTZ NOT NULL,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_quotes_tenant_product
    ON public.quotes (tenant_id, product_id, expires_at DESC);

-- ----------------------------------------------------------------------------
-- 4. orders (versioned CAS + unique idempotency key)
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.orders (
    id               TEXT PRIMARY KEY,
    tenant_id        TEXT NOT NULL REFERENCES public.tenants(id) ON DELETE CASCADE,
    buyer_user_id    TEXT NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
    merchant_id      TEXT NOT NULL REFERENCES public.merchants(id) ON DELETE CASCADE,
    quote_id         TEXT REFERENCES public.quotes(id) ON DELETE SET NULL,
    quote_version    INTEGER NOT NULL DEFAULT 1 CHECK (quote_version >= 1),
    quote_snapshot   JSONB NOT NULL DEFAULT '{}'::jsonb,
    subtotal_vnd     BIGINT NOT NULL CHECK (subtotal_vnd >= 0),
    fee_vnd          BIGINT NOT NULL DEFAULT 0 CHECK (fee_vnd >= 0),
    total_vnd        BIGINT NOT NULL CHECK (total_vnd = subtotal_vnd + fee_vnd AND total_vnd >= 0),
    currency         TEXT NOT NULL DEFAULT 'VND' CHECK (currency = 'VND'),
    status           TEXT NOT NULL CHECK (
        status IN (
            'DRAFT',
            'CONFIRMED',
            'PAYMENT_PENDING',
            'PAID',
            'FULFILLED',
            'CANCELLED',
            'FAILED'
        )
    ),
    version          INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1),
    idempotency_key  TEXT,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (tenant_id, buyer_user_id, idempotency_key)
);

CREATE INDEX IF NOT EXISTS idx_orders_tenant_buyer_status
    ON public.orders (tenant_id, buyer_user_id, status, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_orders_tenant_merchant_status
    ON public.orders (tenant_id, merchant_id, status, created_at DESC);

CREATE TRIGGER trg_orders_updated_at
    BEFORE UPDATE ON public.orders
    FOR EACH ROW EXECUTE FUNCTION public.tp_touch_updated_at();

-- ----------------------------------------------------------------------------
-- 5. order_items
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.order_items (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    order_id        TEXT NOT NULL REFERENCES public.orders(id) ON DELETE CASCADE,
    tenant_id       TEXT NOT NULL REFERENCES public.tenants(id) ON DELETE CASCADE,
    product_id      TEXT NOT NULL REFERENCES public.products(id) ON DELETE RESTRICT,
    sku             TEXT NOT NULL,
    product_name    TEXT NOT NULL,
    quantity        INTEGER NOT NULL CHECK (quantity >= 1),
    unit_price_vnd  BIGINT NOT NULL CHECK (unit_price_vnd >= 0),
    line_total_vnd  BIGINT NOT NULL CHECK (line_total_vnd = unit_price_vnd * quantity AND line_total_vnd >= 0),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_order_items_order
    ON public.order_items (order_id);

-- ----------------------------------------------------------------------------
-- 6. tasks (Personal Assistant)
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.tasks (
    id               TEXT PRIMARY KEY,
    tenant_id        TEXT NOT NULL REFERENCES public.tenants(id) ON DELETE CASCADE,
    user_id          TEXT NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
    title            TEXT NOT NULL,
    description      TEXT NOT NULL DEFAULT '',
    status           TEXT NOT NULL CHECK (status IN ('DRAFT', 'CONFIRMED', 'COMPLETED', 'CANCELLED')),
    due_at           TIMESTAMPTZ,
    timezone         TEXT NOT NULL DEFAULT 'Asia/Ho_Chi_Minh',
    source_order_id  TEXT REFERENCES public.orders(id) ON DELETE SET NULL,
    version          INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1),
    idempotency_key  TEXT,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (tenant_id, user_id, idempotency_key)
);

CREATE INDEX IF NOT EXISTS idx_tasks_tenant_user_due
    ON public.tasks (tenant_id, user_id, status, due_at ASC);

CREATE TRIGGER trg_tasks_updated_at
    BEFORE UPDATE ON public.tasks
    FOR EACH ROW EXECUTE FUNCTION public.tp_touch_updated_at();

-- ----------------------------------------------------------------------------
-- 7. reminders (with business-key deduplication for paid-order reminders)
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.reminders (
    id               TEXT PRIMARY KEY,
    tenant_id        TEXT NOT NULL REFERENCES public.tenants(id) ON DELETE CASCADE,
    user_id          TEXT NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
    task_id          TEXT REFERENCES public.tasks(id) ON DELETE SET NULL,
    order_id         TEXT REFERENCES public.orders(id) ON DELETE SET NULL,
    business_key     TEXT,
    title            TEXT NOT NULL,
    remind_at        TIMESTAMPTZ NOT NULL,
    timezone         TEXT NOT NULL DEFAULT 'Asia/Ho_Chi_Minh',
    status           TEXT NOT NULL CHECK (status IN ('SCHEDULED', 'SENT', 'CANCELLED')),
    idempotency_key  TEXT,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (tenant_id, user_id, business_key),
    UNIQUE (tenant_id, user_id, idempotency_key)
);

CREATE INDEX IF NOT EXISTS idx_reminders_tenant_user_at
    ON public.reminders (tenant_id, user_id, status, remind_at ASC);

CREATE TRIGGER trg_reminders_updated_at
    BEFORE UPDATE ON public.reminders
    FOR EACH ROW EXECUTE FUNCTION public.tp_touch_updated_at();

-- ----------------------------------------------------------------------------
-- 8. media_assets (24h retention, private user scope)
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.media_assets (
    id                   TEXT PRIMARY KEY,
    tenant_id            TEXT NOT NULL REFERENCES public.tenants(id) ON DELETE CASCADE,
    user_id              TEXT NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
    media_type           TEXT NOT NULL CHECK (media_type IN ('audio', 'image', 'qr')),
    mime_type            TEXT NOT NULL,
    storage_path         TEXT NOT NULL,
    byte_size            BIGINT NOT NULL CHECK (byte_size >= 0),
    duration_seconds     NUMERIC(8,2) CHECK (duration_seconds IS NULL OR duration_seconds >= 0),
    sha256_hash          TEXT NOT NULL,
    consent_recorded_at  TIMESTAMPTZ NOT NULL,
    expires_at           TIMESTAMPTZ NOT NULL,
    deleted_at           TIMESTAMPTZ,
    created_at           TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_media_assets_tenant_user_exp
    ON public.media_assets (tenant_id, user_id, expires_at DESC)
    WHERE deleted_at IS NULL;

-- ----------------------------------------------------------------------------
-- 9. extracted_fields (STT/OCR/QR outputs with provenance + human edit)
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.extracted_fields (
    id                    UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    media_id              TEXT NOT NULL REFERENCES public.media_assets(id) ON DELETE CASCADE,
    tenant_id             TEXT NOT NULL REFERENCES public.tenants(id) ON DELETE CASCADE,
    user_id               TEXT NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
    field_name            TEXT NOT NULL,
    field_value           TEXT NOT NULL,
    amount_vnd            BIGINT CHECK (amount_vnd IS NULL OR amount_vnd >= 0),
    confidence            DOUBLE PRECISION NOT NULL CHECK (confidence >= 0.0 AND confidence <= 1.0),
    provenance            TEXT NOT NULL,
    user_corrected_value  TEXT,
    reviewed_at           TIMESTAMPTZ,
    created_at            TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_extracted_fields_media
    ON public.extracted_fields (media_id);

-- ----------------------------------------------------------------------------
-- 10. idempotency_records
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.idempotency_records (
    id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id        TEXT NOT NULL REFERENCES public.tenants(id) ON DELETE CASCADE,
    user_id          TEXT NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
    scope            TEXT NOT NULL,
    idempotency_key  TEXT NOT NULL,
    request_hash     TEXT NOT NULL,
    response_status  INTEGER NOT NULL,
    response_body    JSONB NOT NULL,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    expires_at       TIMESTAMPTZ NOT NULL,
    UNIQUE (tenant_id, user_id, scope, idempotency_key)
);

-- ----------------------------------------------------------------------------
-- Row-Level Security (RLS)
-- ----------------------------------------------------------------------------
ALTER TABLE public.merchants ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.products ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.quotes ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.orders ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.order_items ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.tasks ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.reminders ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.media_assets ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.extracted_fields ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.idempotency_records ENABLE ROW LEVEL SECURITY;

-- merchants, products, quotes: strict tenant isolation
CREATE POLICY merchants_tenant_read ON public.merchants
    FOR SELECT USING (tenant_id = public.tp_current_tenant_id());

CREATE POLICY merchants_owner_write ON public.merchants
    FOR ALL
    USING (tenant_id = public.tp_current_tenant_id() AND owner_user_id = public.tp_current_user_id())
    WITH CHECK (tenant_id = public.tp_current_tenant_id() AND owner_user_id = public.tp_current_user_id());

CREATE POLICY products_tenant_read ON public.products
    FOR SELECT USING (tenant_id = public.tp_current_tenant_id());

CREATE POLICY products_merchant_write ON public.products
    FOR ALL
    USING (
        tenant_id = public.tp_current_tenant_id()
        AND EXISTS (
            SELECT 1 FROM public.merchants m
            WHERE m.id = products.merchant_id
              AND m.tenant_id = public.tp_current_tenant_id()
              AND m.owner_user_id = public.tp_current_user_id()
        )
    )
    WITH CHECK (
        tenant_id = public.tp_current_tenant_id()
        AND EXISTS (
            SELECT 1 FROM public.merchants m
            WHERE m.id = products.merchant_id
              AND m.tenant_id = public.tp_current_tenant_id()
              AND m.owner_user_id = public.tp_current_user_id()
        )
    );

CREATE POLICY quotes_tenant_all ON public.quotes
    FOR ALL
    USING (tenant_id = public.tp_current_tenant_id())
    WITH CHECK (tenant_id = public.tp_current_tenant_id());

-- orders & order_items: buyer OR merchant owner within same tenant
CREATE POLICY orders_scoped_access ON public.orders
    FOR ALL
    USING (
        tenant_id = public.tp_current_tenant_id()
        AND (
            buyer_user_id = public.tp_current_user_id()
            OR EXISTS (
                SELECT 1 FROM public.merchants m
                WHERE m.id = orders.merchant_id
                  AND m.tenant_id = public.tp_current_tenant_id()
                  AND m.owner_user_id = public.tp_current_user_id()
            )
        )
    )
    WITH CHECK (
        tenant_id = public.tp_current_tenant_id()
        AND (
            buyer_user_id = public.tp_current_user_id()
            OR EXISTS (
                SELECT 1 FROM public.merchants m
                WHERE m.id = orders.merchant_id
                  AND m.tenant_id = public.tp_current_tenant_id()
                  AND m.owner_user_id = public.tp_current_user_id()
            )
        )
    );

CREATE POLICY order_items_scoped_access ON public.order_items
    FOR ALL
    USING (
        tenant_id = public.tp_current_tenant_id()
        AND EXISTS (
            SELECT 1 FROM public.orders o
            WHERE o.id = order_items.order_id
              AND o.tenant_id = public.tp_current_tenant_id()
              AND (
                  o.buyer_user_id = public.tp_current_user_id()
                  OR EXISTS (
                      SELECT 1 FROM public.merchants m
                      WHERE m.id = o.merchant_id
                        AND m.owner_user_id = public.tp_current_user_id()
                  )
              )
        )
    )
    WITH CHECK (tenant_id = public.tp_current_tenant_id());

-- tasks & reminders: strict tenant + user owner
CREATE POLICY tasks_own_all ON public.tasks
    FOR ALL
    USING (tenant_id = public.tp_current_tenant_id() AND user_id = public.tp_current_user_id())
    WITH CHECK (tenant_id = public.tp_current_tenant_id() AND user_id = public.tp_current_user_id());

CREATE POLICY reminders_own_all ON public.reminders
    FOR ALL
    USING (tenant_id = public.tp_current_tenant_id() AND user_id = public.tp_current_user_id())
    WITH CHECK (tenant_id = public.tp_current_tenant_id() AND user_id = public.tp_current_user_id());

-- media_assets & extracted_fields: strict tenant + user + non-expired/non-deleted read
CREATE POLICY media_assets_own_read ON public.media_assets
    FOR SELECT USING (
        tenant_id = public.tp_current_tenant_id()
        AND user_id = public.tp_current_user_id()
        AND deleted_at IS NULL
        AND expires_at > NOW()
    );

CREATE POLICY media_assets_own_write ON public.media_assets
    FOR INSERT
    WITH CHECK (tenant_id = public.tp_current_tenant_id() AND user_id = public.tp_current_user_id());

CREATE POLICY media_assets_own_update ON public.media_assets
    FOR UPDATE
    USING (tenant_id = public.tp_current_tenant_id() AND user_id = public.tp_current_user_id())
    WITH CHECK (tenant_id = public.tp_current_tenant_id() AND user_id = public.tp_current_user_id());

CREATE POLICY extracted_fields_own_all ON public.extracted_fields
    FOR ALL
    USING (tenant_id = public.tp_current_tenant_id() AND user_id = public.tp_current_user_id())
    WITH CHECK (tenant_id = public.tp_current_tenant_id() AND user_id = public.tp_current_user_id());

-- idempotency_records: strict tenant + user
CREATE POLICY idempotency_own_all ON public.idempotency_records
    FOR ALL
    USING (tenant_id = public.tp_current_tenant_id() AND user_id = public.tp_current_user_id())
    WITH CHECK (tenant_id = public.tp_current_tenant_id() AND user_id = public.tp_current_user_id());
