#!/usr/bin/env python3
"""
Test script for Google Gemini API Key.
Tests connection, decision/generation model (gemini-2.5-flash) and embedding model.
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
    """Mask key for safe logging (e.g. AIza...wxyz)."""
    if not key:
        return "<CHƯA CẤU HÌNH>"
    clean = key.strip()
    if len(clean) <= 8:
        return "***"
    return f"{clean[:4]}...{clean[-4:]}"


def test_gemini() -> bool:
    print("\n" + "=" * 60)
    print("  KIỂM TRA KẾT NỐI GOOGLE GEMINI API KEY")
    print("=" * 60)

    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    model_name = os.getenv("GEMINI_DECISION_MODEL", "gemini-2.5-flash").strip()
    embed_model = os.getenv("GEMINI_EMBEDDING_MODEL", "gemini-embedding-001").strip()

    print(f"• Decision Model  : {model_name}")
    print(f"• Embedding Model : {embed_model}")
    print(f"• API Key         : {mask_key(api_key)}")

    if not api_key:
        print("\n❌ [FAIL] Chưa cấu hình GEMINI_API_KEY trong file .env!")
        print("  -> Vui lòng mở file .env và điền: GEMINI_API_KEY=AIzaSyxxxxxx")
        return False

    print(f"\n[1/2] Đang gửi yêu cầu sinh văn bản tới model '{model_name}'...")
    start_time = time.perf_counter()

    # Try using google-genai official SDK
    try:
        from google import genai

        client = genai.Client(api_key=api_key)
        response = client.models.generate_content(
            model=model_name,
            contents="Hãy phản hồi ngắn gọn đúng 1 câu: 'Xác nhận kết nối Google Gemini API thành công!' và nêu tên model bạn đang phản hồi.",
        )
        latency_ms = round((time.perf_counter() - start_time) * 1000)
        reply_text = response.text or ""

        print("\n[2/2] Kết quả phản hồi từ Gemini:")
        print(f"  ┌─ Trả lời : {reply_text.strip()}")
        print(f"  └─ Độ trễ  : {latency_ms} ms")

        # Test embedding optional check
        try:
            embed_start = time.perf_counter()
            embed_res = client.models.embed_content(
                model=embed_model,
                contents="TrustPay AI financial agent testing",
            )
            embed_ms = round((time.perf_counter() - embed_start) * 1000)
            dim = len(embed_res.embeddings[0].values) if embed_res.embeddings else 0
            print(f"  └─ Embedding: {embed_model} -> {dim} dimensions ({embed_ms} ms)")
        except Exception as emb_exc:
            print(f"  └─ Embedding lưu ý: {emb_exc} (Model text chính vẫn hoạt động)")

        print("\n✅ [PASS] Google Gemini API Key hoạt động hoàn hảo!")
        return True

    except Exception as exc:
        latency_ms = round((time.perf_counter() - start_time) * 1000)
        err_str = str(exc)
        print(f"\n❌ [FAIL] Gặp lỗi khi gọi Google Gemini API (thời gian: {latency_ms} ms):")
        print(f"  Chi tiết: {err_str}")

        if "API_KEY_INVALID" in err_str or "400" in err_str or "API key not valid" in err_str:
            print("\n  💡 GỢI Ý KHẮC PHỤC:")
            print("  - API Key không hợp lệ. Vui lòng kiểm tra lại trên Google AI Studio:")
            print("    https://aistudio.google.com/app/apikey")
        elif "429" in err_str or "RESOURCE_EXHAUSTED" in err_str or "Quota" in err_str:
            print("\n  💡 GỢI Ý KHẮC PHỤC:")
            print("  - Tài khoản đã vượt quá hạn mức (Rate limit / Quota exceeded).")
            print("  - Thử lại sau ít phút hoặc nâng cấp quota tại Google AI Studio.")
        elif "PERMISSION_DENIED" in err_str or "403" in err_str:
            print("\n  💡 GỢI Ý KHẮC PHỤC:")
            print("  - API Key không có quyền truy cập model này hoặc bị giới hạn IP/domain.")
        elif "connection" in err_str.lower() or "timeout" in err_str.lower():
            print("\n  💡 GỢI Ý KHẮC PHỤC:")
            print("  - Lỗi kết nối mạng tới Google API (generativelanguage.googleapis.com).")
            print("  - Kiểm tra kết nối Internet hoặc DNS.")
        return False


if __name__ == "__main__":
    success = test_gemini()
    sys.exit(0 if success else 1)
