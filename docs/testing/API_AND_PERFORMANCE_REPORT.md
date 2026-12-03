# TRUSTPAY AI — Báo cáo Kiểm thử API & Hiệu năng Thực đo (`TD26-TEFAMP`)

**Thời điểm đo:** 2026-12-03 07:27:46 UTC
**Mục tiêu:** `http://127.0.0.1:8001` (FastAPI Orchestrator) & `http://127.0.0.1:3000` (Next.js App + Same-Origin BFF)

## 1. Kết quả Kiểm thử Hợp đồng API & Bảo mật

| Hạng mục kiểm thử | Trạng thái HTTP | Thời gian (ms) | Kết quả | Ghi chú xác thực |
|---|---:|---:|---|---|
| GET /api/v1/healthz | `200` | 43.53 | **PASS** | Health probe |
| GET /api/v1/readyz (BFF) | `200` | 37.64 | **PASS** | mode=mock |
| 401 Unauthenticated Finance Guard | `401` | 41.57 | **PASS** | No token -> 401 |
| GET /api/v1/commerce/web-search (BFF) | `200` | 623.94 | **PASS** | status=ok mode=real items=5 |
| Tavily PII Firewall Block | `200` | 1.82 | **PASS** | blocked_reason=pii_phone_detected |
| Over-Cap Guardian DENY (KB-PRO-02 1.51M > 1.5M) | `201` | 30.68 | **PASS** | reason=['PER_TX_CAP_EXCEEDED', 'CAP_EXCEEDED'] provider_calls=0 |
| Cross-Tenant Isolation (Tenant B -> A => 403) | `403` | 4.36 | **PASS** | Zero cross-tenant leak |
| E2E Payment Proposal -> Reviewer 403 -> Approve -> Checkout -> PAID | `200` | 24.38 | **PASS** | receipt=RCPT-MOCK-pay-3442b6dcef18 |
| Merchant Confirm Order Draft | `200` | 3.06 | **PASS** | order=ord-411f6fff270b |

## 2. Kết quả Kiểm thử Tải & Hiệu năng Đồng thời (Concurrency Benchmark)

| Kịch bản tải | Workers | Requests | Lỗi (%) | Thông lượng (req/s) | p50 (ms) | p95 (ms) | p99 (ms) |
|---|---:|---:|---:|---:|---:|---:|---:|
| FastAPI Healthz (c=25, n=200) | 25 | 200 | 0.0% | **788.7** | 21.49 | 76.72 | 108.27 |
| Finance Summary Integer Ledger (c=15, n=120) | 15 | 120 | 0.0% | **815.9** | 12.92 | 40.92 | 58.26 |
| Catalog Products Tenant-Scoped (c=25, n=150) | 25 | 150 | 0.0% | **729.4** | 23.55 | 73.56 | 98.16 |
| Next.js BFF -> FastAPI Readyz (c=20, n=100) | 20 | 100 | 0.0% | **201.1** | 51.19 | 292.68 | 304.46 |
| High-Concurrency Burst Finance+Catalog (c=50, n=200) | 50 | 200 | 0.0% | **386.4** | 84.5 | 293.86 | 384.13 |
