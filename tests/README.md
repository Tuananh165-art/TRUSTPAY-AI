# Hướng dẫn kiểm tra API Key (DeepSeek & Google Gemini)

Thư mục này chứa bộ công cụ chẩn đoán và kiểm tra tính hợp lệ của API Key cho **DeepSeek** và **Google Gemini** trước khi chạy hệ thống TrustPay AI.

---

## 1. Cấu hình API Key trong file `.env`

Mở file `.env` ở thư mục gốc của dự án và điền các API Key tương ứng:

```bash
# DeepSeek API (Dùng cho tạo phản hồi, bóc tách hóa đơn & tổng hợp)
DEEPSEEK_API_KEY=sk-xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
DEEPSEEK_BASE_URL=https://api.deepseek.com
DEEPSEEK_MODEL=deepseek-chat

# Google Gemini API (Dùng cho bộ định tuyến Gemini Decision & RAG Embedding)
GEMINI_API_KEY=AIzaSyxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
GEMINI_DECISION_MODEL=gemini-2.5-flash
GEMINI_EMBEDDING_MODEL=gemini-embedding-001

# Đổi sang "hosted" nếu muốn chạy LLM thật (thay vì mock)
AI_PROVIDER_MODE=hosted
```

> **Lưu ý bảo mật**: File `.env` chứa khóa bí mật cá nhân, tuyệt đối không commit lên Git hay chia sẻ công khai.

---

## 2. Cách chạy kiểm tra

### Cách 1: Sử dụng PowerShell script (Được khuyến nghị)
```powershell
# Chạy kiểm tra cả 2 key (DeepSeek + Gemini)
.\tests\run_tests.ps1

# Chỉ kiểm tra DeepSeek
.\tests\run_tests.ps1 -DeepSeekOnly

# Chỉ kiểm tra Google Gemini
.\tests\run_tests.ps1 -GeminiOnly
```

### Cách 2: Sử dụng Python trực tiếp
```bash
# Kiểm tra cả 2 key
python tests/test_all_keys.py

# Kiểm tra riêng DeepSeek
python tests/test_deepseek.py

# Kiểm tra riêng Gemini
python tests/test_gemini.py
```

---

## 3. Các lỗi thường gặp và cách xử lý

| Lỗi | Nguyên nhân | Cách khắc phục |
|---|---|---|
| **401 Unauthorized / Authentication** | API Key sai hoặc bị thu hồi | Kiểm tra lại key tại [DeepSeek Platform](https://platform.deepseek.com/api_keys) hoặc [Google AI Studio](https://aistudio.google.com/app/apikey). |
| **402 Insufficient Balance** *(DeepSeek)* | Tài khoản DeepSeek hết số dư | DeepSeek yêu cầu số dư trả trước. Nạp tiền tại [DeepSeek Top-up](https://platform.deepseek.com/top_up). |
| **429 Too Many Requests / Quota** *(Gemini)* | Vượt quá giới hạn RPM/TPM | Chờ vài phút hoặc chuyển sang gói Pay-as-you-go trên Google AI Studio. |
| **Network Timeout / Connection Error** | Mạng bị chặn hoặc chập chờn | Kiểm tra kết nối Internet, proxy hoặc DNS. |
