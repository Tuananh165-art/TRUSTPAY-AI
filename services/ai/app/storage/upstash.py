"""Small Upstash Redis REST client for the existing cache port."""

from __future__ import annotations

from collections.abc import AsyncIterator
from fnmatch import fnmatchcase
from urllib.parse import urlsplit

import httpx


class UpstashRestClient:
    def __init__(self, url: str, token: str, *, transport: httpx.AsyncBaseTransport | None = None) -> None:
        parsed = urlsplit(url.strip())
        if (parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password
                or parsed.query or parsed.fragment or parsed.path not in ("", "/") or not token.strip()):
            raise ValueError("Upstash requires an HTTPS origin and token")
        self._client = httpx.AsyncClient(
            base_url=url.rstrip("/"), headers={"Authorization": f"Bearer {token.strip()}"},
            timeout=2.0, follow_redirects=False, transport=transport,
        )

    async def _execute(self, *command: object) -> object:
        response = await self._client.post("/", json=list(command))
        response.raise_for_status()
        result = response.json()
        if not isinstance(result, dict) or "error" in result or "result" not in result:
            raise RuntimeError("Upstash command failed")
        return result["result"]

    async def ping(self) -> bool:
        return await self._execute("PING") == "PONG"

    async def get(self, key: str) -> str | None:
        result = await self._execute("GET", key)
        if result is not None and not isinstance(result, str):
            raise RuntimeError("Invalid Upstash GET response")
        return result

    async def set(self, key: str, value: str, *, ex: int) -> None:
        if await self._execute("SET", key, value, "EX", ex) != "OK":
            raise RuntimeError("Upstash SET failed")

    async def scan_iter(self, *, match: str, count: int) -> AsyncIterator[str]:
        cursor = "0"
        while True:
            result = await self._execute("SCAN", cursor, "MATCH", match, "COUNT", count)
            if not isinstance(result, list) or len(result) != 2 or not isinstance(result[1], list):
                raise RuntimeError("Invalid Upstash SCAN response")
            cursor = str(result[0])
            for key in result[1]:
                if isinstance(key, str) and fnmatchcase(key, match):
                    yield key
            if cursor == "0":
                return

    async def delete(self, *keys: str) -> int:
        return int(await self._execute("DEL", *keys)) if keys else 0

    async def aclose(self) -> None:
        await self._client.aclose()
