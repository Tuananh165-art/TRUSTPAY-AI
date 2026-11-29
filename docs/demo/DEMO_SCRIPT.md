# Demo Script (`DEMO_SCRIPT.md`) — TRUSTPAY AI (M1 + M2)

**Duration:** ~4 minutes · **Mode:** Offline Mock Safe Demo (`PAYMENT_MODE=mock`, `ENABLE_LIVE_PAYMENTS=false`, `AI_PROVIDER_MODE=mock`)

---

## 1. Pre-Demo Startup

```powershell
cd d:\1.Cong_Viec\thi\TRUSTPAY-AI
.\scripts\trustpay.ps1 seed
.\scripts\trustpay.ps1 dev
```

Open `http://127.0.0.1:3000/login`. Confirm the top safety banner displays **`DEMO · MOCK MODE`** and explicit non-affiliation notice (zero MoMo branding, zero real money).

---

## 2. Step-by-Step Walkthrough

### Act 1 — Tenant A/B Isolation (`T05`)
1. On `/login`, select **Minh Anh · Cá nhân (Tenant A)** (`demo-token-personal-a`).
2. Note the Finance panel shows: Budget `3.000.000 ₫`, Spent `600.000 ₫`, Reserved `100.000 ₫`, **Available `2.300.000 ₫`**, **Per-tx cap `1.500.000 ₫`**.
3. Switch persona via sidebar dropdown to **Người dùng Tenant B (`demo-token-personal-b`)**: observe React Query cache clears immediately and Tenant B sees only Tenant B's `5.000.000 ₫` budget and zero Tenant A data.
4. Switch back to **Minh Anh · Cá nhân (Tenant A)**.

### Act 2 — North-Star Multi-Agent Flow
1. Enter the Vietnamese prompt:
   > `Tìm bàn phím dưới 1,5 triệu, xem tháng này tôi còn đủ ngân sách không, mua giúp tôi nếu phù hợp và nhắc tôi ngày giao`
2. Watch the **live SSE timeline** (`Shopping` + `Finance` parallel reads -> `Payment` + `Personal` proposals -> `Evaluator` deterministic check).
3. Inspect **Shopping Cards (`3/3`)**:
   - `KB-COMPACT-03` (`915.000 ₫` — **Trong hạn mức**)
   - `KB-MECH-01` (`1.230.000 ₫` — **Trong hạn mức**)
   - `KB-PRO-02` (`1.510.000 ₫` — **Vượt hạn mức GD**)
4. Click **Mở Payment Review (Trusted UI)** on the drafted proposal card (`/review/[proposalId]`).
5. Point out:
   - `provider_call_count` = **`0 lượt gọi`** before approval.
   - **Mở checkout (Mock)** is **disabled** until **Xác nhận điều khoản** is clicked.
6. Click **Xác nhận điều khoản** (terms hash + `expected_version` + `Idempotency-Key` verified; still `0 lượt gọi`), then click **Mở checkout (Mock)** (`CHECKOUT_PENDING`, `1 lượt gọi`).
7. Highlight the `T19` warning banner: *"Redirect / ảnh chụp màn hình KHÔNG xác nhận thanh toán — chỉ sự kiện đối soát từ Guardian mới chuyển PAID"*.
8. Click **Sự kiện PAID** -> canonical `PAID` receipt appears (`Đã đối soát`).
9. Return to **Workspace** (`/`) -> **Công việc & Nhắc lịch (GMT+7)** shows the newly created delivery reminder (`Nhắc lịch tự động sau thanh toán (1)`).

### Act 3 — Policy Deny (`provider_call_count == 0`) & OCR/VietQR Mismatch (`T06`)
1. Back on Workspace, click **Lập đơn & Đề xuất thanh toán** on `KB-PRO-02` (`1.510.000 ₫`), then open **Payment Review**: Guardian returns **`DENY`** (`PER_TX_CAP_EXCEEDED`), **Mở checkout (Mock)** stays disabled, and `provider_call_count == 0`.
2. Open **Hóa đơn/QR** modal, enter expected amount `1230000` + a `999000` VietQR payload -> **Phân tích OCR & VietQR** triggers the red **mismatch alert** (`Cảnh báo lệch số tiền`) with editable manual fields and zero auto-payment.

---

## 3. Clean Shutdown

```powershell
.\scripts\trustpay.ps1 down
```
