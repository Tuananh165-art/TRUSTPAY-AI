#!/usr/bin/env python3
"""
Diagnostic runner for all AI provider keys in TRUSTPAY AI.
Runs DeepSeek and Google Gemini tests and prints a consolidated summary report.
"""

from __future__ import annotations

import sys
from pathlib import Path

# Add tests directory to sys.path
tests_dir = Path(__file__).resolve().parent
if str(tests_dir) not in sys.path:
    sys.path.insert(0, str(tests_dir))

from test_deepseek import test_deepseek
from test_gemini import test_gemini


def run_all() -> int:
    print("\n" + "=" * 65)
    print("      TRUSTPAY AI — BỘ KIỂM TRA TOÀN DIỆN API KEY LLM")
    print("=" * 65)

    deepseek_ok = test_deepseek()
    gemini_ok = test_gemini()

    print("\n" + "=" * 65)
    print("                     BÁO CÁO TỔNG HỢP")
    print("=" * 65)
    ds_status = "✅ PASS" if deepseek_ok else "❌ FAIL"
    gm_status = "✅ PASS" if gemini_ok else "❌ FAIL"

    print(f"  1. DeepSeek API (deepseek-chat)    : {ds_status}")
    print(f"  2. Google Gemini (gemini-2.5-flash): {gm_status}")
    print("=" * 65)

    if deepseek_ok and gemini_ok:
        print("\n🎉 Chúc mừng! Cả 2 API Key đều hợp lệ và sẵn sàng phục vụ hệ thống.")
        print("   AI_PROVIDER_MODE chỉ nhận mock hoặc real; diagnostic này không tự đổi chế độ runtime.\n")
        return 0
    else:
        print("\n⚠️ Một hoặc nhiều API Key chưa cấu hình hoặc gặp lỗi.")
        print("   Vui lòng kiểm tra lại cấu hình trong file .env theo hướng dẫn trên.\n")
        return 1


if __name__ == "__main__":
    exit_code = run_all()
    sys.exit(exit_code)
