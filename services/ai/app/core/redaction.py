"""Recursive PII, secret, reasoning_content, and raw media blob redactor (T23)."""

from __future__ import annotations

import re
from typing import Any

REDACTED = "[REDACTED]"
REDACTED_MEDIA = "[REDACTED_MEDIA_BLOB]"

# Sensitive keys whose values are always masked (case-insensitive substring or exact match)
_SENSITIVE_KEY_EXACT = {
    "reasoning_content",
    "authorization",
    "x-demo-token",
    "cookie",
    "set-cookie",
    "password",
    "secret",
    "api_key",
    "apikey",
    "access_token",
    "refresh_token",
    "service_role_key",
    "jwt_secret",
    "a2a_shared_secret",
    "deepseek_api_key",
    "gemini_api_key",
    "tavily_api_key",
    "langsmith_api_key",
    "supabase_service_role_key",
    "supabase_jwt_secret",
    "supabase_anon_key",
    "database_url",
    "card_number",
    "bank_account",
    "account_number",
    "cvv",
    "pin",
}

_MEDIA_BLOB_KEYS = {
    "image_base64",
    "audio_base64",
    "file_base64",
    "raw_bytes",
    "audio_bytes",
    "image_bytes",
    "data_uri",
    "b64_json",
}

# Patterns in strings
_SECRET_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    # Bearer tokens / JWTs
    (re.compile(r"(?i)\bBearer\s+[A-Za-z0-9\-._~+/]+=*"), "Bearer [REDACTED]"),
    # JWT three-part base64url strings
    (re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b"), REDACTED),
    # OpenAI / DeepSeek style keys
    (re.compile(r"\bsk-[A-Za-z0-9_-]{12,}\b"), REDACTED),
    # Google / Gemini API keys
    (re.compile(r"\bAIza[0-9A-Za-z_-]{16,}\b"), REDACTED),
    # Tavily API keys
    (re.compile(r"\btvly-[A-Za-z0-9_-]{10,}\b"), REDACTED),
    # LangSmith API keys
    (re.compile(r"\blsv2_[A-Za-z0-9_-]{10,}\b"), REDACTED),
    # Data URI base64 blobs (audio/image)
    (
        re.compile(r"data:(?:image|audio|application)/[a-zA-Z0-9.+-]+;base64,[A-Za-z0-9+/=]{32,}"),
        REDACTED_MEDIA,
    ),
    # Long raw base64 blobs (>= 128 chars continuous base64 with no spaces)
    (re.compile(r"(?<![A-Za-z0-9+/])[A-Za-z0-9+/]{128,}={0,2}(?![A-Za-z0-9+/])"), REDACTED_MEDIA),
    # Postgres / Redis URLs with embedded credentials
    (re.compile(r"\b(?:postgres(?:ql)?|redis)://[^:\s]+:[^@\s]+@[^\s]+"), REDACTED),
    # Email addresses
    (re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"), "[REDACTED_EMAIL]"),
    # Vietnamese / international phone numbers (e.g. 0912345678, +84912345678, 090-123-4567)
    (re.compile(r"(?<!\d)(?:\+84|0)(?:[\s.-]?\d){8,10}(?!\d)"), "[REDACTED_PHONE]"),
    # Bank / card numbers: 12-19 digits optionally separated by spaces or hyphens
    (re.compile(r"(?<!\d)(?:\d{4}[\s-]?){3,4}\d{1,4}(?!\d)"), "[REDACTED_ACCOUNT]"),
]


def redact_string(value: str) -> str:
    """Redact API keys, Bearer tokens, JWTs, emails, phones, bank/card numbers, and media blobs."""
    if not value:
        return value
    out = value
    for pattern, replacement in _SECRET_PATTERNS:
        out = pattern.sub(replacement, out)
    return out


def _is_sensitive_key(key: str) -> bool:
    lower = key.lower().strip()
    if lower in _SENSITIVE_KEY_EXACT:
        return True
    if any(
        suffix in lower
        for suffix in ("_api_key", "_secret", "_token", "_password", "reasoning_content")
    ):
        return True
    return False


def _is_media_blob_key(key: str) -> bool:
    return key.lower().strip() in _MEDIA_BLOB_KEYS


def redact_value(obj: Any, *, max_depth: int = 16) -> Any:
    """Recursively redact sensitive keys and string patterns in dicts, lists, and tuples."""
    if max_depth <= 0:
        return "[REDACTED_DEPTH_LIMIT]"

    if obj is None or isinstance(obj, (bool, int, float)):
        return obj

    if isinstance(obj, bytes):
        return f"[REDACTED_BYTES:{len(obj)}]"

    if isinstance(obj, str):
        return redact_string(obj)

    if isinstance(obj, dict):
        sanitized: dict[str, Any] = {}
        for k, v in obj.items():
            key_str = str(k)
            if _is_media_blob_key(key_str):
                sanitized[key_str] = REDACTED_MEDIA
            elif _is_sensitive_key(key_str):
                sanitized[key_str] = REDACTED
            else:
                sanitized[key_str] = redact_value(v, max_depth=max_depth - 1)
        return sanitized

    if isinstance(obj, list):
        return [redact_value(item, max_depth=max_depth - 1) for item in obj]

    if isinstance(obj, tuple):
        return [redact_value(item, max_depth=max_depth - 1) for item in obj]

    if isinstance(obj, set):
        return [redact_value(item, max_depth=max_depth - 1) for item in obj]

    # Fallback for custom objects (e.g., Pydantic models)
    if hasattr(obj, "model_dump"):
        return redact_value(obj.model_dump(mode="json"), max_depth=max_depth - 1)

    return redact_string(str(obj))
