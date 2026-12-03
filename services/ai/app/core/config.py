"""Application configuration loaded from repo root .env via pydantic-settings."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# services/ai/app/core/config.py -> parents[4] is repo root (d:\1.Cong_Viec\thi\TRUSTPAY-AI)
_REPO_ROOT = Path(__file__).resolve().parents[4]
_DEFAULT_ENV_FILE = _REPO_ROOT / ".env"


class Settings(BaseSettings):
    """Runtime settings for TrustPay AI service.

    Never prints raw secret values in logs or presence reports.
    """

    model_config = SettingsConfigDict(
        env_file=str(_DEFAULT_ENV_FILE),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # 1. Runtime & Safety Modes
    APP_ENV: Literal["development", "test", "staging", "production"] = "development"
    PAYMENT_MODE: Literal["mock", "sandbox", "live"] = "mock"
    ENABLE_LIVE_PAYMENTS: bool = False
    AI_PROVIDER_MODE: Literal["mock", "real"] = "mock"
    STORAGE_BACKEND: Literal["memory", "postgres"] = "memory"
    LANGSMITH_TRACING: bool = False

    @field_validator("AI_PROVIDER_MODE", mode="before")
    @classmethod
    def _normalize_ai_provider_mode(cls, value: object) -> object:
        """Accept 'live' (used in docs/.env.example) as an alias for 'real'."""
        if isinstance(value, str):
            normalized = value.strip().lower()
            if normalized == "live":
                return "real"
            return normalized
        return value

    # 2. Supabase, Postgres & Redis
    SUPABASE_URL: str = ""
    SUPABASE_ANON_KEY: str = ""
    SUPABASE_SERVICE_ROLE_KEY: str = ""
    SUPABASE_JWT_SECRET: str = ""
    DATABASE_URL: str = ""
    REDIS_URL: str = "redis://127.0.0.1:6379/0"
    UPSTASH_REDIS_REST_URL: str = ""
    UPSTASH_REDIS_REST_TOKEN: str = ""

    # 3. LLM, Embedding & Search Providers
    DEEPSEEK_API_KEY: str = ""
    DEEPSEEK_BASE_URL: str = "https://api.deepseek.com"
    DEEPSEEK_MODEL: str = "deepseek-chat"
    DEEPSEEK_TIMEOUT_SECONDS: float = 30.0
    DEEPSEEK_MAX_RETRIES: int = 2
    DEEPSEEK_MAX_TOKENS: int = 1024

    GEMINI_API_KEY: str = ""
    GEMINI_DECISION_MODEL: str = "gemini-2.5-flash"
    GEMINI_EVAL_MODEL: str = "gemini-2.5-flash"
    GEMINI_EMBEDDING_MODEL: str = "gemini-embedding-001"
    EMBEDDING_DIM: int = Field(default=768, ge=64, le=3072)
    GEMINI_TIMEOUT_SECONDS: float = 30.0
    GEMINI_MAX_RETRIES: int = 2

    TAVILY_API_KEY: str = ""

    TYPESAFE_API_KEY: str = ""
    TYPESAFE_BASE_URL: str = "https://api.typesafe.ai"
    TYPESAFE_MODEL: str = "jev-latest"
    ENABLE_TYPESAFE_CHAT_ROUTING: bool = False

    LANGSMITH_API_KEY: str = ""
    LANGSMITH_PROJECT: str = "trustpay-ai-m1-m2"

    ENABLE_TAVILY_SEARCH: bool = False

    # 4. Internal Service & A2A Config
    A2A_SHARED_SECRET: str = "dev-a2a-shared-secret-change-me"
    A2A_SALES_URL: str = "http://127.0.0.1:8002"
    A2A_TRUSTED_PEERS: str = "http://127.0.0.1:8002"

    GUARDIAN_INTERNAL_URL: str = "http://127.0.0.1:8080"
    AI_SERVICE_URL: str = "http://127.0.0.1:8001"

    # 5. Voice, OCR & Media Constraints
    STT_MODEL: str = "base"
    OCR_LANG: str = "vi"
    MAX_AUDIO_SECONDS: int = 60
    MAX_UPLOAD_BYTES: int = 10_485_760
    MEDIA_RETENTION_HOURS: int = 24

    @property
    def trusted_peers_list(self) -> list[str]:
        return [p.strip() for p in self.A2A_TRUSTED_PEERS.split(",") if p.strip()]

    def assert_safe_startup(self) -> None:
        """Enforce hard safety invariant: live payments are forbidden in M1/M2."""
        if self.PAYMENT_MODE == "live":
            raise RuntimeError("PAYMENT_MODE=live is strictly forbidden in M1/M2.")
        if self.ENABLE_LIVE_PAYMENTS:
            raise RuntimeError(
                "ENABLE_LIVE_PAYMENTS=true is strictly forbidden; TrustPay AI M1/M2 is mock/sandbox only."
            )
        if self.STORAGE_BACKEND == "postgres" and not self.DATABASE_URL.strip():
            raise RuntimeError("STORAGE_BACKEND=postgres requires DATABASE_URL.")

    def startup_presence_report(self) -> dict[str, object]:
        """Return non-secret boolean presence and safe non-secret mode flags ONLY."""
        return {
            "app_env": self.APP_ENV,
            "payment_mode": self.PAYMENT_MODE,
            "enable_live_payments": self.ENABLE_LIVE_PAYMENTS,
            "ai_provider_mode": self.AI_PROVIDER_MODE,
            "storage_backend": self.STORAGE_BACKEND,
            "langsmith_tracing": self.LANGSMITH_TRACING,
            "embedding_dim": self.EMBEDDING_DIM,
            "secrets_present": {
                "SUPABASE_URL": bool(self.SUPABASE_URL.strip()),
                "SUPABASE_ANON_KEY": bool(self.SUPABASE_ANON_KEY.strip()),
                "SUPABASE_SERVICE_ROLE_KEY": bool(self.SUPABASE_SERVICE_ROLE_KEY.strip()),
                "SUPABASE_JWT_SECRET": bool(self.SUPABASE_JWT_SECRET.strip()),
                "DATABASE_URL": bool(self.DATABASE_URL.strip()),
                "REDIS_URL": bool(self.REDIS_URL.strip()),
                "UPSTASH_REDIS_REST_URL": bool(self.UPSTASH_REDIS_REST_URL.strip()),
                "UPSTASH_REDIS_REST_TOKEN": bool(self.UPSTASH_REDIS_REST_TOKEN.strip()),
                "DEEPSEEK_API_KEY": bool(self.DEEPSEEK_API_KEY.strip()),
                "GEMINI_API_KEY": bool(self.GEMINI_API_KEY.strip()),
                "TAVILY_API_KEY": bool(self.TAVILY_API_KEY.strip()),
                "TYPESAFE_API_KEY": bool(self.TYPESAFE_API_KEY.strip()),
                "LANGSMITH_API_KEY": bool(self.LANGSMITH_API_KEY.strip()),
                "A2A_SHARED_SECRET": bool(self.A2A_SHARED_SECRET.strip()),
            },
        }


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached Settings instance after enforcing startup safety checks."""
    settings = Settings()
    settings.assert_safe_startup()
    return settings
