"""DeepSeek text/tool-calling adapter via OpenAI SDK with reasoning_content stripping (T23)."""

from __future__ import annotations

import asyncio
import json
from typing import Any

from openai import AsyncOpenAI

from app.core.config import Settings, get_settings
from app.core.errors import ProviderError
from app.core.redaction import redact_string
from app.core.telemetry import get_logger, get_telemetry_collector
from app.llm.base import TextGenerationAdapter, TextGenerationResult, ToolCallSpec

_LOGGER = get_logger("trustpay.ai.llm.deepseek")


def strip_reasoning_content(payload: Any) -> Any:
    """Recursively remove `reasoning_content` from any dict/list payload (T23)."""
    if isinstance(payload, dict):
        return {
            k: strip_reasoning_content(v)
            for k, v in payload.items()
            if str(k) != "reasoning_content"
        }
    if isinstance(payload, list):
        return [strip_reasoning_content(item) for item in payload]
    return payload


class DeepSeekAdapter(TextGenerationAdapter):
    """DeepSeek adapter using OpenAI-compatible async client."""

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        client: Any | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._client = client

    def _get_client(self) -> Any:
        if self._client is not None:
            return self._client
        api_key = self._settings.DEEPSEEK_API_KEY.strip()
        if not api_key:
            raise ProviderError(
                "DEEPSEEK_API_KEY is not configured",
                code="DEEPSEEK_KEY_MISSING",
            )
        self._client = AsyncOpenAI(
            api_key=api_key,
            base_url=self._settings.DEEPSEEK_BASE_URL,
            timeout=self._settings.DEEPSEEK_TIMEOUT_SECONDS,
            max_retries=self._settings.DEEPSEEK_MAX_RETRIES,
        )
        return self._client

    async def generate(
        self,
        messages: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]] | None = None,
        json_mode: bool = False,
        max_tokens: int | None = None,
        temperature: float = 0.2,
    ) -> TextGenerationResult:
        collector = get_telemetry_collector()
        sanitized_messages = strip_reasoning_content(messages)
        token_budget = min(
            max_tokens if max_tokens is not None else self._settings.DEEPSEEK_MAX_TOKENS,
            self._settings.DEEPSEEK_MAX_TOKENS,
        )

        kwargs: dict[str, Any] = {
            "model": self._settings.DEEPSEEK_MODEL,
            "messages": sanitized_messages,
            "max_tokens": token_budget,
            "temperature": temperature,
            "extra_body": {"thinking": {"type": "disabled"}},
        }
        if tools:
            kwargs["tools"] = tools
        if json_mode:
            kwargs["response_format"] = {"type": "json_object"}

        with collector.measure(
            "deepseek_generate",
            logger=_LOGGER,
            metadata={"model": self._settings.DEEPSEEK_MODEL, "json_mode": json_mode},
        ) as usage_bag:
            try:
                client = self._get_client()
                response = await asyncio.wait_for(
                    client.chat.completions.create(**kwargs),
                    timeout=self._settings.DEEPSEEK_TIMEOUT_SECONDS + 2.0,
                )
            except ProviderError:
                raise
            except Exception as exc:
                raise ProviderError(
                    f"DeepSeek request failed: {redact_string(type(exc).__name__)}",
                    code="DEEPSEEK_ERROR",
                ) from exc

            choices = getattr(response, "choices", None) or []
            if not choices:
                raise ProviderError("DeepSeek returned empty choices", code="DEEPSEEK_EMPTY")

            choice = choices[0]
            msg = getattr(choice, "message", None)
            # Explicitly drop reasoning_content if present on SDK message object
            if hasattr(msg, "reasoning_content"):
                try:
                    delattr(msg, "reasoning_content")
                except Exception:
                    pass

            content = getattr(msg, "content", None) or ""
            raw_tool_calls = getattr(msg, "tool_calls", None) or []
            parsed_calls: list[ToolCallSpec] = []
            for tc in raw_tool_calls:
                fn = getattr(tc, "function", None)
                name = getattr(fn, "name", "") if fn else ""
                raw_args = getattr(fn, "arguments", "{}") if fn else "{}"
                try:
                    args_dict = (
                        json.loads(raw_args)
                        if isinstance(raw_args, str)
                        else dict(raw_args or {})
                    )
                except Exception:
                    args_dict = {"_raw": str(raw_args)}
                parsed_calls.append(
                    ToolCallSpec(
                        id=str(getattr(tc, "id", "")),
                        name=str(name),
                        arguments=strip_reasoning_content(args_dict),
                    )
                )

            usage = getattr(response, "usage", None)
            prompt_tokens = int(getattr(usage, "prompt_tokens", 0) or 0)
            completion_tokens = int(getattr(usage, "completion_tokens", 0) or 0)
            usage_bag["prompt_tokens"] = prompt_tokens
            usage_bag["completion_tokens"] = completion_tokens

            return TextGenerationResult(
                text=str(content),
                tool_calls=parsed_calls,
                model_id=str(getattr(response, "model", self._settings.DEEPSEEK_MODEL)),
                provider_mode="real",
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                finish_reason=str(getattr(choice, "finish_reason", "stop") or "stop"),
            )
