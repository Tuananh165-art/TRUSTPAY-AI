# HƯỚNG DẪN SỬ DỤNG — TRUSTPAY AI (Đội TD26-TEFAMP)
> *Bản nháp tối ưu 1 trang A4 — sẵn sàng đưa vào mẫu Word của Ban Tổ Chức.*

**Mã đội:** `TD26-TEFAMP` · **Trưởng nhóm:** Nguyễn Phước Anh Dũng  
**Sản phẩm:** TRUSTPAY AI — Trợ lý Đa Tác Tử Mua sắm, Quản lý Tài chính Cá nhân & Kiểm duyệt Thanh toán An toàn

---

## 1. Truy cập nhanh & Tài khoản dùng thử
- **Liên kết sản phẩm:** `<Điền URL deploy thực tế / http://localhost:3000/login khi chấm local>`
- **Đăng nhập nhanh 1-click trên màn hình Đăng nhập:**

| Tài khoản dùng thử | Vai trò | Số dư & Hạn mức / Tình huống kiểm thử |
|---|---|---|
| **Minh Anh · Cá nhân (Tenant A)** | Người dùng mua sắm | Ngân sách 3.000.000 ₫ · Đã chi 600.000 ₫ · Tạm giữ 100.000 ₫ · **Khả dụng 2.300.000 ₫** · Hạn mức GD: **1.500.000 ₫** |
| **Tài khoản mới · Sổ trống** | Kiểm thử thiếu dữ liệu | Kiểm chứng AI từ chối suy đoán số dư khi chưa có sổ chi tiêu |
| **Shop TechVN · Chủ shop** | Quản lý bán hàng | Xem tồn kho, duyệt đơn nháp 1 lần, xem trước tin nhắn khách |
| **Kiểm duyệt viên (Reviewer)** | Giám sát Read-only | Chỉ xem Nhật ký Kiểm toán Guardian & thu hồi quyền ủy quyền |
| **Người dùng Tenant B** | Kiểm thử cô lập dữ liệu | Xác nhận cách ly dữ liệu tuyệt đối (truy cập chéo trả HTTP 403) |

---

## 2. Quy trình trải nghiệm 4 bước (Trong 3 phút)

1. **Bước 1 — Đăng nhập & Khám phá Workspace:**  
   Chọn **Minh Anh · Cá nhân (Tenant A)** → bấm **Vào Workspace**. Quan sát bảng **Ngân sách & Sổ chi tiêu (VND)** bên phải luôn cập nhật số khả dụng thực tế (`2.300.000 ₫`).
2. **Bước 2 — Hỏi đa nhiệm bằng tiếng Việt & Tìm link mua sắm Web/Google:**  
   Chọn chip gợi ý nhanh hoặc nhập:  
   *“Tìm bàn phím cơ dưới 1,5 triệu, kiểm tra ngân sách tháng này, lập đề xuất thanh toán nếu hợp lệ và nhắc tôi lịch nhận hàng.”*  
   - **Tiến trình 5 Trợ lý** chạy trực tiếp qua SSE (Shopping, Finance, Personal, Payment, Evaluator).  
   - Hệ thống hiển thị đồng thời **Sản phẩm có sẵn (bảo vệ qua Guardian)** và **Sản phẩm tìm thấy trên Web / Google** kèm đường dẫn mở thẳng trang bán hàng và Google Shopping.
3. **Bước 3 — Kiểm duyệt & Xác nhận 2 bước (Anti-Dark-Pattern):**  
   Bấm **Xem xét & Xác nhận thanh toán** trên Đề xuất thanh toán.  
   - Kiểm tra hóa đơn chi tiết (Tạm tính, Phí giao dịch, Tổng thanh toán); mở mục **Chi tiết xác thực & kiểm toán** nếu muốn kiểm tra chữ ký SHA-256 của điều khoản.  
   - **Bước 1:** Bấm **Xác nhận điều khoản** (bộ đếm cổng thanh toán vẫn là **0 lượt gọi**).  
   - **Bước 2:** Bấm **Mở checkout (Mock)** → chuyển sang `CHECKOUT_PENDING` → kích hoạt **Sự kiện PAID** để nhận **Biên lai đối soát**. (Nếu chọn sản phẩm `KB-PRO-02` giá `1.510.000 ₫` vượt trần `1.500.000 ₫`, Guardian tự động **Từ chối** và giữ **0 lượt gọi cổng thanh toán**).
4. **Bước 4 — Quét VietQR/Hóa đơn, Chuyển khoản & Kiểm toán:**  
   - Bấm **Hóa đơn/QR** để thử quét mã VietQR lệch số tiền/tên shop (cảnh báo CRC-16 & lệch thông tin trước khi cho phép sửa).  
   - Nhập lệnh chuyển tiền nhanh để xem **Hóa đơn chuyển tiền (Fintech Bill)**, hoặc vào **Kiểm toán** (`/audit`) để xem lịch sử kiểm duyệt & **Thu hồi quyền (Revoke)**.
