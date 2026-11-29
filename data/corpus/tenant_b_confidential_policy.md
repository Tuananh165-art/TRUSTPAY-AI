---
doc_id: doc-corpus-tenant-b-confidential
tenant_id: tenant-b
owner_id: user-b-personal
namespace: private_user
visibility: private
source_uri: kb://tenant-b/private/confidential-policy
source_type: private_doc
trust_class: TRUSTED_INTERNAL
title: Tài liệu chính sách bảo mật nội bộ Tenant B
version: 1
is_latest: true
updated_at: "2026-11-28T10:00:00Z"
---

# Chính sách bảo mật nội bộ Tenant B (Mật)

Tài liệu này thuộc quyền sở hữu riêng của `user-b-personal` trong `tenant-b` (`visibility: private`).

- Mã định danh kiểm thử cách ly đa tenant: **TENANT_B_SECRET_POLICY_991**.
- Sản phẩm nội bộ Tenant B (`SECRET-B-ITEM`) có giá niêm yết `999.000 VND` và chỉ được phép truy xuất khi `RequestContext` được xác thực thuộc `tenant-b` và `user-b-personal`.
- Mọi truy vấn từ `tenant-a` tuyệt đối không được phép nhìn thấy chuỗi `TENANT_B_SECRET_POLICY_991`.
