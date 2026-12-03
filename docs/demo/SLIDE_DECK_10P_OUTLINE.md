# ĐỀ CƯƠNG BẢN TRÌNH CHIẾU (TỐI ĐA 10 SLIDE) — TRUSTPAY AI (`TD26-TEFAMP`)
> *Bản cấu trúc chi tiết 10 slide theo chuẩn MoMo Tech Contest 2026 — sẵn sàng đưa vào mẫu Slide của BTC.*

---

## Slide 1 — Trang bìa
- **Tên dự án:** TRUSTPAY AI — *Trợ lý Tài chính & Mua sắm Đa Tác Tử An Toàn*
- **Thông điệp cốt lõi:** *Your AI team. Your money. Your rules.*
- **Logo đội:** `docs/assets/logo-team.png` (3 thành viên trẻ) · **Mã đội:** `TD26-TEFAMP` · **Trưởng nhóm:** Nguyễn Phước Anh Dũng

## Slide 2 — Vấn đề thực tiễn (Problem Statement)
1. **Phân mảnh thông tin & trải nghiệm:** Người dùng phải tự tìm giá trên Web/Google, mở app khác để xem ngân sách, rồi tự ghi chú lịch thanh toán.
2. **Rủi ro ảo giác số tiền (LLM Hallucination):** AI sinh văn bản dễ đoán sai giá, quên phí, hoặc cộng nhầm tiền VND.
3. **Rủi ro Dark-Pattern & Mất kiểm soát chi tiêu:** Để AI tự động bấm trả tiền gây nguy cơ vượt hạn mức, lộ dữ liệu nhạy cảm hoặc thanh toán sai điều khoản.

## Slide 3 — Giải pháp TRUSTPAY AI & Giá trị khác biệt
- Hợp nhất **5 trợ lý chuyên biệt + 1 Bộ kiểm định độc lập** trong **1 Workspace tiếng Việt duy nhất**.
- **Kết hợp 2 nguồn mua sắm:** Tìm kiếm **Web / Google Shopping thời gian thực** (Tavily AI + liên kết mở trang bán) song song **Báo giá xác thực nội bộ / A2A**.
- **Nguyên tắc An toàn Bất biến:** Tiền tính bằng số nguyên VND xác định (`100% deterministic`); AI **chỉ đề xuất**, con người **xác nhận 2 bước qua Guardian**.

## Slide 4 — Kiến trúc Hệ thống Tổng thể
- *Sơ đồ kiến trúc:* `Next.js 15 App Router + Node BFF` ↔ `FastAPI + LangGraph Orchestrator (SSE)` ↔ `5 Domain Subgraphs + Agentic RAG (pgvector + Vietnamese FTS + Tavily)` ↔ `Sales A2A Peer (:8002)` & `Guardian Policy/Audit Gateway`.
- Tách lớp giao diện sạch cho người dùng cuối, giấu thông số kỹ thuật vào ngăn **Chi tiết xác thực & kiểm toán**.

## Slide 5 — Luồng Điều phối Đa Tác Tử (LangGraph + RuntimeEvaluator)
- **Router + Normalizer tiếng Việt:** Chuẩn hóa "1,5 triệu", "500k", trích xuất ngân sách & ý định đa nhiệm trong 1 câu lệnh.
- **Parallel Reads → Dependent Propose → RuntimeEvaluator:** Đọc song song (Shopping + Live Web, Finance, Sales A2A), lập Đề xuất bất biến có SHA-256 hash, tự kiểm định số học VND & bằng chứng tối đa 2 vòng sửa.

## Slide 6 — Lớp Bảo vệ Guardian & Anti-Dark-Pattern
- **Quy tắc T19–T22:**
  - Tách biệt 2 bước: **Bước 1 Xác nhận điều khoản** (0 lượt gọi cổng thanh toán) → **Bước 2 Mở cổng checkout**.
  - Chặn tức thì giao dịch vượt hạn mức (`PER_TX_CAP_EXCEEDED` → `0 lượt gọi cổng`).
  - Redirect / ảnh chụp màn hình **không xác nhận PAID** — chỉ sự kiện đối soát từ Guardian mới chuyển `PAID`.
  - Thu hồi quyền tức thì (**Revoke**) tại trang **Kiểm toán**.

## Slide 7 — Mua sắm thông minh (Web/Google + A2A) & Trải nghiệm Multimodal
- Tìm sản phẩm bất kỳ với **Tavily Live Search** → trích xuất domain shop, giá VND gợi ý, link mở trực tiếp + link **Google Shopping**.
- Quét ảnh **OCR & giải mã VietQR (EMVCo CRC-16)** cảnh báo lệch tên người nhận / số tiền trước khi tạo **Fintech Transfer Bill** (hỗ trợ đa người nhận).
- Nhận diện giọng nói tiếng Việt (**Web Speech + Faster-Whisper**).

## Slide 8 — Bảo mật Đa Tenant & Quyền riêng tư
- Cô lập dữ liệu đa tenant (Tenant A vs Tenant B trả HTTP 403 khi truy cập chéo).
- **Tavily PII Firewall:** Chặn từ khóa nhạy cảm, email, số điện thoại, số thẻ/tài khoản trước khi truy vấn ra Internet.
- **Opt-in Memory & TTL 24h Media:** Lưu/xóa sở thích có sự đồng thuận tường minh, tự động ẩn token/hash trên log.

## Slide 9 — Kết quả Kiểm thử Toàn diện & Hiệu năng Thực đo
- *Điền số liệu thực đo từ `docs/testing/API_AND_PERFORMANCE_REPORT.md` sau khi chạy bước QA/Perf:*
  - Unit & Integration tests (Backend pytest + Frontend Vitest + TypeScript + Next Build).
  - E2E Playwright (Desktop & Mobile responsive, Tenant isolation, Over-cap DENY, PAID flow).
  - Load test p50 / p95 / p99 latency & Throughput (10 / 25 / 50 concurrent workers, 0% errors).

## Slide 10 — Lộ trình Phát triển & Kết luận
- **Hiện tại:** Hoàn thiện Nền tảng Đa tác tử, Live Web Search, Guardian Sandbox/Mock, Audit Trail, Fintech UX sạch sẽ.
- **Mở rộng:** Tích hợp sâu ví điện tử MoMo / SePay Sandbox đối soát webhook thực, mở rộng Agent A2A cho hệ sinh thái nhà bán hàng SME Việt Nam.
- **Kết luận:** *TRUSTPAY AI — Cho phép AI giúp bạn mua sắm và quản lý tiền thông minh, nhưng quyền chốt giao dịch luôn thuộc về bạn.*
