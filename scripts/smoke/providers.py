"""Opt-in provider connectivity checks with sanitized output."""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from pathlib import Path
from typing import Any

_REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO_ROOT / "services" / "ai"))

from app.core.config import Settings  # noqa: E402

PROVIDERS = ("deepseek", "gemini", "tavily", "langsmith", "typesafe")


def _configured(provider: str, settings: Settings) -> bool:
    if settings.AI_PROVIDER_MODE != "real":
        return False
    return {
        "deepseek": bool(settings.DEEPSEEK_API_KEY.strip()),
        "gemini": bool(settings.GEMINI_API_KEY.strip()),
        "tavily": settings.ENABLE_TAVILY_SEARCH and bool(settings.TAVILY_API_KEY.strip()),
        "langsmith": bool(settings.LANGSMITH_API_KEY.strip()),
        "typesafe": bool(settings.TYPESAFE_API_KEY.strip()),
    }[provider]


async def _probe(provider: str, settings: Settings) -> str:
    if provider == "deepseek":
        from app.llm.deepseek import DeepSeekAdapter

        result = await DeepSeekAdapter(settings).generate(
            [{"role": "user", "content": "Reply with exactly TRUSTPAY_SMOKE_OK."}]
        )
        return result.provider_mode
    if provider == "gemini":
        from app.llm.gemini import GeminiDecisionRouter

        result = await GeminiDecisionRouter(settings).route_intent(
            "Connectivity check: say whether this is a greeting."
        )
        return result.provider_mode
    if provider == "tavily":
        from app.rag.tavily_tool import TavilyPublicSearchTool

        result = await TavilyPublicSearchTool(api_key=settings.TAVILY_API_KEY).search(
            "TrustPay AI public provider connectivity check"
        )
        return "real" if result.status == "ok" and result.provider_mode == "real" else result.provider_mode

    if provider == "typesafe":
        from app.llm.typesafe import TypeSafeDecisionAdapter

        result = await TypeSafeDecisionAdapter(settings).classify("Find a synthetic keyboard product.")
        return result.provider_mode

    from langsmith import Client

    client: Any = Client(api_key=settings.LANGSMITH_API_KEY)
    projects = client.list_projects(limit=1)
    next(iter(projects), None)  # Force the read-only request; do not display workspace data.
    return "real"


def main(argv: list[str] | None = None, *, settings: Settings | None = None) -> int:
    parser = argparse.ArgumentParser(description="Opt-in provider connectivity smoke check")
    parser.add_argument("--provider", choices=PROVIDERS, required=True)
    args = parser.parse_args(argv)
    config = settings or Settings()

    if os.getenv("TRUSTPAY_RUN_PROVIDER_SMOKE") != "1" or not _configured(args.provider, config):
        print(f"BLOCKED:{args.provider}")
        return 2
    try:
        outcome = asyncio.run(_probe(args.provider, config))
    except Exception:
        print(f"FAIL:{args.provider}")
        return 1
    if outcome != "real":
        print(f"FAIL:{args.provider}")
        return 1
    print(f"PASS:{args.provider}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
