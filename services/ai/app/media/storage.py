"""Server-only access to the private Supabase media bucket."""

from urllib.parse import quote

import httpx

from app.core.config import Settings


class PrivateMediaStorage:
    bucket = "trustpay-private-media"

    def __init__(self, settings: Settings) -> None:
        if not settings.SUPABASE_URL or not settings.SUPABASE_SERVICE_ROLE_KEY:
            raise RuntimeError("Private media requires Supabase Storage configuration")
        self.url = settings.SUPABASE_URL.rstrip("/") + "/storage/v1"
        self.headers = {
            "apikey": settings.SUPABASE_SERVICE_ROLE_KEY,
            "Authorization": f"Bearer {settings.SUPABASE_SERVICE_ROLE_KEY}",
        }

    async def upload(self, path: str, data: bytes, mime: str) -> None:
        async with httpx.AsyncClient(timeout=15) as client:
            response = await client.post(
                f"{self.url}/object/{self.bucket}/{quote(path, safe='/')}",
                headers={**self.headers, "Content-Type": mime, "Cache-Control": "no-store"},
                content=data,
            )
            response.raise_for_status()

    async def sign(self, path: str, seconds: int) -> str:
        async with httpx.AsyncClient(timeout=10) as client:
            response = await client.post(
                f"{self.url}/object/sign/{self.bucket}/{quote(path, safe='/')}",
                headers=self.headers, json={"expiresIn": seconds},
            )
            response.raise_for_status()
            return "/storage/v1" + response.json()["signedURL"]

    async def delete(self, path: str) -> None:
        async with httpx.AsyncClient(timeout=15) as client:
            response = await client.request(
                "DELETE", f"{self.url}/object/{self.bucket}",
                headers=self.headers, json={"prefixes": [path]},
            )
            response.raise_for_status()
