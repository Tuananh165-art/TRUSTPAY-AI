"""Bounded, non-authoritative Jev choice adapter for synthetic evaluation."""

from __future__ import annotations

import math
from typing import Literal
from urllib.parse import urlsplit

import httpx
from pydantic import BaseModel, Field

from app.core.config import Settings
from app.core.errors import ProviderError
from app.core.redaction import redact_string


class TypeSafeChoice(BaseModel):
    choice: Literal["shopping", "other"]
    confidence: float = Field(ge=0, le=1, allow_inf_nan=False)
    model_id: str
    provider_mode: Literal["real"] = "real"


class TypeSafeDecisionAdapter:
    """Classify bounded chat input; it cannot authorize or execute a payment."""

    def __init__(self, settings: Settings, *, transport: httpx.AsyncBaseTransport | None = None) -> None:
        parsed = urlsplit(settings.TYPESAFE_BASE_URL.strip())
        if (parsed.scheme != "https" or parsed.hostname != "api.typesafe.ai" or parsed.username
                or parsed.password or parsed.query or parsed.fragment or parsed.port not in (None, 443)
                or parsed.path.rstrip("/") not in ("", "/v1", "/v1/systemone")):
            raise ValueError("Invalid TypeSafe API URL")
        if not settings.TYPESAFE_API_KEY.strip():
            raise ValueError("TypeSafe API key is not configured")
        self._settings = settings
        self._transport = transport

    async def classify(self, text: str) -> TypeSafeChoice:
        state = redact_string(text)[:1000]
        payload = {"model": self._settings.TYPESAFE_MODEL, "state": state, "questions": {
            "intent": {"type": "choice", "instructions": "Classify the main intent of this text.",
                "criteria": {"shopping": "Looking for or comparing products", "other": "Any other request"}}
        }}
        try:
            async with httpx.AsyncClient(timeout=10, follow_redirects=False, transport=self._transport) as client:
                response = await client.post("https://api.typesafe.ai/v1/systemone", json=payload,
                    headers={"Authorization": f"Bearer {self._settings.TYPESAFE_API_KEY.strip()}"})
                response.raise_for_status()
                body = response.json()
            answer = body["answers"]["intent"]
            probabilities = answer["probabilities"]
            if (answer["type"] != "choice" or set(probabilities) != {"shopping", "other"}
                    or any(not isinstance(v, (float, int)) or isinstance(v, bool) or not math.isfinite(v)
                           or not 0 <= v <= 1 for v in probabilities.values())
                    or abs(sum(probabilities.values()) - 1) > 0.05
                    or answer["choice"] not in probabilities
                    or probabilities[answer["choice"]] < max(probabilities.values())):
                raise ValueError("Invalid TypeSafe response")
            return TypeSafeChoice(choice=answer["choice"], confidence=answer["confidence"], model_id=body["model"])
        except Exception as exc:
            raise ProviderError("TypeSafe decision unavailable or invalid", code="TYPESAFE_ERROR") from exc
