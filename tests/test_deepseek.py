#!/usr/bin/env python3
"""
Test script for DeepSeek API Key.
Tests connection, authentication, model response, and latency.
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

# Auto-load .env from repository root or current directory
try:
    from dotenv import load_dotenv

    repo_root = Path(__file__).resolve().parent.parent
    env_path = repo_root / ".env"
    if env_path.exists():
        load_dotenv(dotenv_path=env_path)
    else:
        load_dotenv()
except ImportError:
    pass


def mask_key(key: str) -> str:
    """Mask key for safe logging (e.g. sk-1234...wxyz)."""
    if not key:
        return "<CHƯA CẤU HÌNH>"
    clean = key.strip()
    if len(clean) <= 8:
        return "***"
    return f"{clean[:4]}...{clean[-4:]}"


def test_deepseek() -> bool:
    print("\n" + "=" * 60)
    print("  KIỂM TRA KẾT NỐI DEEPSEEK API KEY")
    print("=" * 60)

    api_key = os.getenv("DEEPSEEK_API_KEY", "").strip()
    base_url = os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com").strip().rstrip("/")
    model = os.getenv("DEEPSEEK_MODEL", "deepseek-chat").strip()

    print(f"• Base URL : {base_url}")
    print(f"• Model    : {model}")
    print(f"• API Key  : {mask_key(api_key)}")

    if not api_key:
        print("\n❌ [FAIL] Chưa cấu hình DEEPSEEK_API_KEY trong file .env!")
        print("  -> Vui lòng mở file .env và điền: DEEPSEEK_API_KEY=sk-xxxxxx")
        return False

    print("\n[1/2] Đang gửi yêu cầu kiểm tra tới DeepSeek...")
    start_time = time.perf_counter()

    # Try using OpenAI client first, fallback to httpx
    try:
        from openai import OpenAI

        client = OpenAI(api_key=api_key, base_url=base_url, timeout=30.0)
        response = client.chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": "Bạn là trợ lý AI kiểm tra kết nối API."},
                {
                    "role": "user",
                    "content": "Hãy phản hồi ngắn gọn đúng 1 câu: 'Xác nhận kết nối DeepSeek API thành công!' và nêu tên model bạn đang phản hồi.",
                },
            ],
            max_tokens=60,
            temperature=0.2,
        )
        latency_ms = round((time.perf_counter() - start_time) * 1000)
        content = response.choices[0].message.content or ""
        tokens_used = getattr(response, "usage", None)

        print("\n[2/2] Kết quả phản hồi từ DeepSeek:")
        print(f"  ┌─ Trả lời : {content.strip()}")
        print(f"  ├─ Độ trễ  : {latency_ms} ms")
        if tokens_used:
            print(
                f"  └─ Tokens  : prompt={tokens_used.prompt_tokens}, "
                f"completion={tokens_used.completion_tokens}, "
                f"total={tokens_used.total_tokens}"
            )
        print("\n✅ [PASS] DeepSeek API Key hoạt động hoàn hảo!")
        return True

    except Exception as exc:
        latency_ms = round((time.perf_counter() - start_time) * 1000)
        err_str = str(exc)
        print(f"\n❌ [FAIL] Gặp lỗi khi gọi DeepSeek API (thời gian: {latency_ms} ms):")
        print(f"  Chi tiết: {err_str}")

        if "401" in err_str or "Authentication" in err_str:
            print("\n  💡 GỢI Ý KHẮC PHỤC:")
            print("  - API Key không hợp lệ hoặc đã hết hạn.")
            print("  - Hãy kiểm tra lại key trên trang: https://platform.deepseek.com/api_keys")
        elif "402" in err_str or "Insufficient Balance" in err_str or "quota" in err_str.lower():
            print("\n  💡 GỢI Ý KHẮC PHỤC:")
            print("  - Tài khoản DeepSeek đã hết số dư (Balance = 0).")
            print("  - Cần nạp số dư tối thiểu tại: https://platform.deepseek.com/top_up")
        elif "connection" in err_str.lower() or "timeout" in err_str.lower():
            print("\n  💡 GỢI Ý KHẮC PHỤC:")
            print("  - Lỗi kết nối mạng tới https://api.deepseek.com.")
            print("  - Kiểm tra kết nối Internet hoặc cấu hình proxy/VPN.")
        return False


if __name__ == "__main__":
    success = test_deepseek()
    sys.exit(0 if success else 1)
