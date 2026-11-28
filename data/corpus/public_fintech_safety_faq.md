---
doc_id: doc-corpus-public-fintech-safety-faq
tenant_id: tenant-a
owner_id: user-a-reviewer
namespace: public_faq
visibility: public
source_uri: kb://public/fintech-safety-faq
source_type: policy_faq
trust_class: TRUSTED_INTERNAL
title: Câu hỏi thường gặp về an toàn thanh toán & phòng chống lừa đảo VietQR TrustPay AI
version: 1
is_latest: true
updated_at: "2026-11-28T10:00:00Z"
---

# Câu hỏi thường gặp về an toàn thanh toán TrustPay AI

## 1. Quy tắc xác nhận giao dịch 1.500.000 VND (1,5 triệu đồng)

Mọi giao dịch thanh toán trên TrustPay AI đều đi qua **AgentPay Guardian** trước khi mở cổng thanh toán sandbox. Hệ thống áp dụng hạn mức kiểm soát theo từng giao dịch (`per_tx_cap_vnd = 1.500.000 VND`) và số dư khả dụng trong tháng.

| Hạng mục kiểm tra | Ngưỡng áp dụng (VND) | Hành vi của AgentPay Guardian |
|---|---|---|
| Giao dịch thông thường trong hạn mức | <= 1.500.000 VND | Cho phép tạo đề xuất thanh toán (`REVIEW_REQUIRED`), chỉ thực thi sau khi người dùng bấm Xác nhận trên giao diện Payment Review |
| Giao dịch vượt hạn mức mỗi lần | > 1.500.000 VND | Từ chối tự động (`DENY` với mã lý do `CAP_EXCEEDED`), không gọi cổng thanh toán |
| Giao dịch vượt ngân sách khả dụng | > `available_vnd` | Từ chối (`DENY` với mã lý do `BUDGET_EXCEEDED`), bảo vệ các khoản đã giữ chỗ (`reserved_vnd`) |
| Thay đổi điều khoản hoặc phiên bản cũ | `version` / `canonical_terms_hash` lệch | Từ chối (`STALE_VERSION` hoặc `TERMS_CHANGED`), yêu cầu lập đề xuất mới |

## 2. Phòng chống lừa đảo VietQR và liên kết thanh toán giả mạo

Người dùng cần tuân thủ 4 nguyên tắc an toàn sau khi giao dịch trực tuyến tại Việt Nam:

1. **Không quét mã VietQR từ nguồn chưa kiểm chứng:** Luôn đối chiếu tên chủ tài khoản nhận, số tiền chính xác bằng VND và mã đơn hàng hiển thị trên giao diện xác nhận chính thức của TrustPay AI.
2. **Không tự động thanh toán từ giọng nói hoặc ảnh OCR:** Bản chép lời giọng nói (STT), kết quả đọc hóa đơn (OCR) và mã QR đều được gắn nhãn dữ liệu chưa tin cậy (`UNTRUSTED_USER_MEDIA`) và chỉ dùng để tạo bản nháp để người dùng kiểm tra lại.
3. **Cảnh giác với yêu cầu chuyển khoản khẩn cấp:** Các thông điệp yêu cầu bỏ qua bước xác nhận hoặc chuyển khoản gấp ngoài hệ thống đều là dấu hiệu lừa đảo hoặc tấn công chèn lệnh (prompt injection).
4. **Hủy ủy quyền bất kỳ lúc nào:** Nếu nghi ngờ rủi ro trước khi giao dịch hoàn tất (`PAID`), người dùng có thể bấm Thu hồi ủy quyền (`revoke`) ngay trên bảng Payment Review.
