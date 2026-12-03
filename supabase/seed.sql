-- ============================================================================
-- Seed:   supabase/seed.sql
-- Owner:  db-storage-lead (A03)
-- Scope:  Idempotent deterministic seed for Tenant A & Tenant B (M1 + M2)
-- Notes:  - Zero real credentials or live payment keys.
--         - Matches PLAN.md v2.0 worked_example numbers and catalog SKUs.
-- ============================================================================

BEGIN;

-- ----------------------------------------------------------------------------
-- 1. Tenants
-- ----------------------------------------------------------------------------
INSERT INTO public.tenants (id, slug, name, locale, status)
VALUES
    ('tenant-a', 'tenant-a', 'TrustPay Demo Workspace (Tenant A)', 'vi-VN', 'active'),
    ('tenant-b', 'tenant-b', 'Isolated Competitor Workspace (Tenant B)', 'vi-VN', 'active')
ON CONFLICT (id) DO UPDATE SET
    slug = EXCLUDED.slug,
    name = EXCLUDED.name,
    locale = EXCLUDED.locale,
    status = EXCLUDED.status;

-- ----------------------------------------------------------------------------
-- 2. Profiles (deterministic synthetic demo personas)
-- ----------------------------------------------------------------------------
INSERT INTO public.profiles (id, email, display_name, locale, timezone)
VALUES
    ('user-a-personal', 'personal-a@demo.trustpay.local', 'Minh Nguyen (Personal A)', 'vi-VN', 'Asia/Ho_Chi_Minh'),
    ('user-a-merchant', 'merchant-a@demo.trustpay.local', 'TechShop Owner (Merchant A)', 'vi-VN', 'Asia/Ho_Chi_Minh'),
    ('user-a-reviewer', 'reviewer-a@demo.trustpay.local', 'Guardian Reviewer (Read-Only A)', 'vi-VN', 'Asia/Ho_Chi_Minh'),
    ('user-a-empty', 'empty-a@demo.trustpay.local', 'Lan Tran (Empty Ledger A)', 'vi-VN', 'Asia/Ho_Chi_Minh'),
    ('user-b-personal', 'personal-b@demo.trustpay.local', 'User B (Isolated Tenant B)', 'vi-VN', 'Asia/Ho_Chi_Minh')
ON CONFLICT (id) DO UPDATE SET
    email = EXCLUDED.email,
    display_name = EXCLUDED.display_name,
    locale = EXCLUDED.locale,
    timezone = EXCLUDED.timezone;

-- ----------------------------------------------------------------------------
-- 3. Memberships
-- ----------------------------------------------------------------------------
INSERT INTO public.memberships (tenant_id, user_id, role, status)
VALUES
    ('tenant-a', 'user-a-personal', 'personal', 'active'),
    ('tenant-a', 'user-a-merchant', 'merchant', 'active'),
    ('tenant-a', 'user-a-reviewer', 'reviewer', 'active'),
    ('tenant-a', 'user-a-empty', 'personal', 'active'),
    ('tenant-b', 'user-b-personal', 'personal', 'active')
ON CONFLICT (tenant_id, user_id) DO UPDATE SET
    role = EXCLUDED.role,
    status = EXCLUDED.status;

-- ----------------------------------------------------------------------------
-- 4. Merchants
-- ----------------------------------------------------------------------------
INSERT INTO public.merchants (id, tenant_id, owner_user_id, display_name, masked_account_ref, status, verified)
VALUES
    ('merchant-a-techshop', 'tenant-a', 'user-a-merchant', 'TechShop VN (Demo)', 'DEMO-TECHSHOP-***88', 'active', TRUE),
    ('merchant-b-other', 'tenant-b', 'user-b-personal', 'OtherShop B (Isolated)', 'DEMO-OTHERB-***99', 'active', TRUE)
ON CONFLICT (id) DO UPDATE SET
    tenant_id = EXCLUDED.tenant_id,
    owner_user_id = EXCLUDED.owner_user_id,
    display_name = EXCLUDED.display_name,
    masked_account_ref = EXCLUDED.masked_account_ref,
    status = EXCLUDED.status,
    verified = EXCLUDED.verified;

-- ----------------------------------------------------------------------------
-- 5. Products (exact PLAN.md v2.0 VND integer figures)
-- ----------------------------------------------------------------------------
INSERT INTO public.products (
    id, tenant_id, merchant_id, sku, name, category, description,
    unit_price_vnd, fee_vnd, stock_qty, currency, source_uri, version, is_active, metadata
)
VALUES
    (
        'prod-kb-mech-01', 'tenant-a', 'merchant-a-techshop', 'KB-MECH-01',
        'Bàn phím cơ Keychron K2 Pro (Brown Switch)', 'keyboard',
        'Bàn phím cơ không dây 75%, switch nâu gõ êm, hỗ trợ macOS/Windows, bảo hành 12 tháng.',
        1200000, 30000, 12, 'VND',
        'catalog://tenant-a/merchant-a-techshop/KB-MECH-01', 1, TRUE,
        '{"warranty_months": 12, "switch": "brown", "layout": "75%"}'::jsonb
    ),
    (
        'prod-kb-pro-02', 'tenant-a', 'merchant-a-techshop', 'KB-PRO-02',
        'Bàn phím cơ Custom Aluminium 75%', 'keyboard',
        'Bàn phím cơ khung nhôm CNC gasket-mount, hot-swap, có màn hình OLED.',
        1450000, 60000, 5, 'VND',
        'catalog://tenant-a/merchant-a-techshop/KB-PRO-02', 1, TRUE,
        '{"warranty_months": 24, "switch": "linear", "layout": "75%", "note": "total 1,510,000 exceeds 1.5M per-tx cap"}'::jsonb
    ),
    (
        'prod-kb-compact-03', 'tenant-a', 'merchant-a-techshop', 'KB-COMPACT-03',
        'Bàn phím cơ Compact 65% Silent', 'keyboard',
        'Bàn phím cơ nhỏ gọn 65%, keycap PBT double-shot, kết nối Type-C.',
        890000, 25000, 20, 'VND',
        'catalog://tenant-a/merchant-a-techshop/KB-COMPACT-03', 1, TRUE,
        '{"warranty_months": 12, "switch": "red", "layout": "65%"}'::jsonb
    ),
    (
        'prod-mouse-01', 'tenant-a', 'merchant-a-techshop', 'MOUSE-01',
        'Chuột công thái học Wireless Demo', 'mouse',
        'Chuột không dây êm nhẹ, pin 60 ngày, phù hợp văn phòng.',
        450000, 20000, 30, 'VND',
        'catalog://tenant-a/merchant-a-techshop/MOUSE-01', 1, TRUE,
        '{"warranty_months": 12, "dpi": 4000}'::jsonb
    ),
    (
        'prod-secret-b-item', 'tenant-b', 'merchant-b-other', 'SECRET-B-ITEM',
        'Sản phẩm nội bộ Tenant B', 'internal',
        'Mặt hàng riêng tư chỉ dành cho Tenant B để kiểm tra cách ly đa tenant.',
        999000, 10000, 3, 'VND',
        'catalog://tenant-b/merchant-b-other/SECRET-B-ITEM', 1, TRUE,
        '{"confidential_tenant": "tenant-b"}'::jsonb
    )
ON CONFLICT (id) DO UPDATE SET
    name = EXCLUDED.name,
    category = EXCLUDED.category,
    description = EXCLUDED.description,
    unit_price_vnd = EXCLUDED.unit_price_vnd,
    fee_vnd = EXCLUDED.fee_vnd,
    stock_qty = EXCLUDED.stock_qty,
    source_uri = EXCLUDED.source_uri,
    version = EXCLUDED.version,
    is_active = EXCLUDED.is_active,
    metadata = EXCLUDED.metadata;

-- ----------------------------------------------------------------------------
-- 6. Deterministic Quotes
-- ----------------------------------------------------------------------------
INSERT INTO public.quotes (
    id, tenant_id, merchant_id, product_id, sku, quantity,
    unit_price_vnd, fee_vnd, total_vnd, currency, quote_version,
    source_type, source_uri, expires_at
)
VALUES
    (
        'quote-a-kb-mech-01', 'tenant-a', 'merchant-a-techshop', 'prod-kb-mech-01', 'KB-MECH-01', 1,
        1200000, 30000, 1230000, 'VND', 1,
        'merchant_catalog', 'catalog://tenant-a/merchant-a-techshop/KB-MECH-01',
        TIMESTAMPTZ '2026-12-31T23:59:59+07:00'
    ),
    (
        'quote-a-kb-pro-02', 'tenant-a', 'merchant-a-techshop', 'prod-kb-pro-02', 'KB-PRO-02', 1,
        1450000, 60000, 1510000, 'VND', 1,
        'merchant_catalog', 'catalog://tenant-a/merchant-a-techshop/KB-PRO-02',
        TIMESTAMPTZ '2026-12-31T23:59:59+07:00'
    ),
    (
        'quote-a-kb-compact-03', 'tenant-a', 'merchant-a-techshop', 'prod-kb-compact-03', 'KB-COMPACT-03', 1,
        890000, 25000, 915000, 'VND', 1,
        'merchant_catalog', 'catalog://tenant-a/merchant-a-techshop/KB-COMPACT-03',
        TIMESTAMPTZ '2026-12-31T23:59:59+07:00'
    ),
    (
        'quote-a-mouse-01', 'tenant-a', 'merchant-a-techshop', 'prod-mouse-01', 'MOUSE-01', 1,
        450000, 20000, 470000, 'VND', 1,
        'merchant_catalog', 'catalog://tenant-a/merchant-a-techshop/MOUSE-01',
        TIMESTAMPTZ '2026-12-31T23:59:59+07:00'
    ),
    (
        'quote-b-secret-01', 'tenant-b', 'merchant-b-other', 'prod-secret-b-item', 'SECRET-B-ITEM', 1,
        999000, 10000, 1009000, 'VND', 1,
        'merchant_catalog', 'catalog://tenant-b/merchant-b-other/SECRET-B-ITEM',
        TIMESTAMPTZ '2026-12-31T23:59:59+07:00'
    )
ON CONFLICT (id) DO UPDATE SET
    unit_price_vnd = EXCLUDED.unit_price_vnd,
    fee_vnd = EXCLUDED.fee_vnd,
    total_vnd = EXCLUDED.total_vnd,
    quote_version = EXCLUDED.quote_version,
    expires_at = EXCLUDED.expires_at;

-- ----------------------------------------------------------------------------
-- 7. Initial Knowledge Documents Metadata (chunks & embeddings loaded via seed_data.py)
-- ----------------------------------------------------------------------------
INSERT INTO public.knowledge_documents (
    id, tenant_id, owner_id, namespace, visibility, source_uri, source_type,
    trust_class, title, locale, content_hash, version, is_latest, status, corpus_source, metadata
)
VALUES
    (
        'doc-public-safety-faq-v1', 'tenant-a', 'user-a-reviewer', 'public_faq', 'public',
        'kb://public/safety-faq-v1', 'policy_faq', 'TRUSTED_INTERNAL',
        'Chính sách an toàn thanh toán & xác nhận giao dịch TrustPay AI', 'vi-VN',
        'sha256:seed-public-safety-faq-v1', 1, TRUE, 'active', 'synthetic',
        '{"topic": "payment_safety", "requires_explicit_approval": true}'::jsonb
    ),
    (
        'doc-a-techshop-policy-v1', 'tenant-a', 'user-a-merchant', 'merchant_catalog', 'tenant',
        'kb://tenant-a/techshop/return-shipping-v1', 'merchant_policy', 'TRUSTED_INTERNAL',
        'Chính sách giao hàng & đổi trả TechShop VN', 'vi-VN',
        'sha256:seed-a-techshop-policy-v1', 1, TRUE, 'active', 'synthetic',
        '{"merchant_id": "merchant-a-techshop", "shipping_sla_days": 2}'::jsonb
    ),
    (
        'doc-a-finance-edu-v1', 'tenant-a', 'user-a-personal', 'personal_finance_edu', 'public',
        'kb://public/personal-finance-50-30-20', 'education_guide', 'TRUSTED_INTERNAL',
        'Hướng dẫn quản lý ngân sách cá nhân theo tháng', 'vi-VN',
        'sha256:seed-a-finance-edu-v1', 1, TRUE, 'active', 'synthetic',
        '{"topic": "budgeting"}'::jsonb
    ),
    (
        'doc-b-confidential-v1', 'tenant-b', 'user-b-personal', 'private_user', 'private',
        'kb://tenant-b/private/secret-policy-v1', 'private_doc', 'TRUSTED_INTERNAL',
        'Tài liệu nội bộ riêng tư Tenant B', 'vi-VN',
        'sha256:seed-b-confidential-v1', 1, TRUE, 'active', 'synthetic',
        '{"canary": "TENANT_B_SECRET_CANARY"}'::jsonb
    )
ON CONFLICT (id) DO UPDATE SET
    title = EXCLUDED.title,
    content_hash = EXCLUDED.content_hash,
    version = EXCLUDED.version,
    is_latest = EXCLUDED.is_latest,
    status = EXCLUDED.status,
    metadata = EXCLUDED.metadata;

COMMIT;
