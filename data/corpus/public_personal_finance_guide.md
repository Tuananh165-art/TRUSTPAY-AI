---
doc_id: doc-corpus-public-personal-finance-guide
tenant_id: tenant-a
owner_id: user-a-personal
namespace: personal_finance_edu
visibility: public
source_uri: kb://public/personal-finance-guide
source_type: education_guide
trust_class: TRUSTED_INTERNAL
title: Hướng dẫn quản lý ngân sách cá nhân 50-30-20 và quỹ dự phòng theo VND
version: 1
is_latest: true
updated_at: "2026-11-28T10:00:00Z"
---

# Hướng dẫn quản lý ngân sách cá nhân theo tháng

## 1. Quy tắc phân bổ 50-30-20

Quy tắc **50-30-20** giúp cá nhân kiểm soát dòng tiền hàng tháng bằng đơn vị tiền tệ số nguyên VND, tránh chi tiêu vượt quá khả năng chi trả:

| Nhóm chi tiêu | Tỷ lệ đề xuất | Ví dụ với ngân sách 10.000.000 VND/tháng | Mục đích sử dụng |
|---|---|---|---|
| Nhu cầu thiết yếu (Needs) | 50% | 5.000.000 VND | Ăn uống, nhà ở, điện nước, internet, đi lại nội thành |
| Mong muốn cá nhân (Wants) | 30% | 3.000.000 VND | Mua sắm thiết bị làm việc, bàn phím cơ, giải trí |
| Tiết kiệm & Quỹ dự phòng (Savings) | 20% | 2.000.000 VND | Quỹ dự phòng khẩn cấp, tích lũy mục tiêu dài hạn |

## 2. Công thức tính ngân sách khả dụng và khoản giữ chỗ

Trong hệ thống TrustPay AI, số dư khả dụng trong tháng được tính hoàn toàn bằng phép toán xác định trên số nguyên VND:

- `available_vnd = max(budget_vnd - spent_vnd - reserved_vnd, 0)`
- Khoản đã chi (`spent_vnd`) là tổng các bút toán ở trạng thái `POSTED`.
- Khoản giữ chỗ (`reserved_vnd`) là các khoản đang chờ xác nhận hoặc đang xử lý thanh toán (`CHECKOUT_PENDING` / `UNKNOWN`).

**Ví dụ minh họa chuẩn:** Nếu ngân sách tháng là `3.000.000 VND`, đã chi `600.000 VND`, đang giữ chỗ `100.000 VND`, thì số dư khả dụng còn lại là `2.300.000 VND`. Khi muốn mua sản phẩm giá `1.230.000 VND` (đã gồm phí vận chuyển), giao dịch vừa nằm trong số dư khả dụng (`2.300.000 VND`), vừa không vượt hạn mức mỗi giao dịch (`1.500.000 VND`).

## 3. Nguyên tắc quỹ dự phòng

Nên duy trì quỹ dự phòng khẩn cấp tối thiểu bằng 3 đến 6 tháng chi phí sinh hoạt thiết yếu. Không sử dụng quỹ dự phòng cho các giao dịch mua sắm bốc đồng; mọi khoản chi lớn cần tách riêng ngân sách và rà soát lại trước khi xác nhận thanh toán.
