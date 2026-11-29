"""Server-derived RequestContext authentication (demo tokens + Supabase HS256 JWT).

NEVER reads identity, tenant, or role from request body.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Annotated, Any, Literal

from fastapi import Header, Request

from app.core.config import Settings, get_settings
from app.core.contracts import RequestContext
from app.core.errors import AuthError


@dataclass(frozen=True)
class _DemoPrincipal:
    user_id: str
    tenant_id: str
    role: Literal["personal", "merchant", "reviewer", "service"]
    session_id: str
    locale: str = "vi-VN"
    timezone: str = "Asia/Ho_Chi_Minh"


SEEDED_DEMO_TOKENS: dict[str, _DemoPrincipal] = {
    "demo-token-personal-a": _DemoPrincipal(
        user_id="user-a-personal",
        tenant_id="tenant-a",
        role="personal",
        session_id="sess-demo-personal-a",
    ),
    "demo-token-merchant-a": _DemoPrincipal(
        user_id="user-a-merchant",
        tenant_id="tenant-a",
        role="merchant",
        session_id="sess-demo-merchant-a",
    ),
    "demo-token-reviewer-a": _DemoPrincipal(
        user_id="user-a-reviewer",
        tenant_id="tenant-a",
        role="reviewer",
        session_id="sess-demo-reviewer-a",
    ),
    "demo-token-personal-b": _DemoPrincipal(
        user_id="user-b-personal",
        tenant_id="tenant-b",
        role="personal",
        session_id="sess-demo-personal-b",
    ),
    "demo-token-empty-a": _DemoPrincipal(
        user_id="user-a-empty",
        tenant_id="tenant-a",
        role="personal",
        session_id="sess-demo-empty-a",
    ),
}

_VALID_ROLES = {"personal", "merchant", "reviewer", "service"}


def _b64url_decode(segment: str) -> bytes:
    padding = "=" * (-len(segment) % 4)
    return base64.urlsafe_b64decode(segment + padding)


def verify_hs256_jwt(token: str, secret: str) -> dict[str, Any]:
    """Verify an HS256 JWT signature and expiration using stdlib hmac/hashlib."""
    parts = token.split(".")
    if len(parts) != 3:
        raise AuthError("Malformed JWT token")

    header_b64, payload_b64, sig_b64 = parts
    try:
        header = json.loads(_b64url_decode(header_b64).decode("utf-8"))
        payload = json.loads(_b64url_decode(payload_b64).decode("utf-8"))
        provided_sig = _b64url_decode(sig_b64)
    except Exception as exc:
        raise AuthError("Invalid JWT encoding") from exc

    if header.get("alg") != "HS256":
        raise AuthError("Unsupported JWT algorithm")

    signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
    expected_sig = hmac.new(
        secret.encode("utf-8"), signing_input, hashlib.sha256
    ).digest()
    if not hmac.compare_digest(provided_sig, expected_sig):
        raise AuthError("Invalid JWT signature")

    now = int(time.time())
    exp = payload.get("exp")
    if exp is not None:
        if not isinstance(exp, (int, float)) or int(exp) < now:
            raise AuthError("Expired JWT token")

    nbf = payload.get("nbf")
    if nbf is not None:
        if not isinstance(nbf, (int, float)) or int(nbf) > now:
            raise AuthError("JWT token not yet valid")

    return payload


def _extract_bearer_token(authorization: str | None) -> str | None:
    if not authorization:
        return None
    parts = authorization.strip().split(None, 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        raise AuthError("Authorization header must use Bearer scheme")
    token = parts[1].strip()
    if not token:
        raise AuthError("Empty Bearer token")
    return token


def _role_from_claims(claims: dict[str, Any]) -> Literal["personal", "merchant", "reviewer", "service"]:
    app_meta = claims.get("app_metadata") if isinstance(claims.get("app_metadata"), dict) else {}
    user_meta = claims.get("user_metadata") if isinstance(claims.get("user_metadata"), dict) else {}
    raw_role = (
        app_meta.get("trustpay_role")
        or user_meta.get("trustpay_role")
        or claims.get("trustpay_role")
        or claims.get("role")
        or "personal"
    )
    if raw_role in _VALID_ROLES:
        return raw_role  # type: ignore[return-value]
    if raw_role == "authenticated":
        return "personal"
    if raw_role == "service_role":
        return "service"
    return "personal"


def resolve_request_context(
    *,
    authorization: str | None = None,
    x_demo_token: str | None = None,
    request_id: str | None = None,
    thread_id: str | None = None,
    locale: str | None = None,
    settings: Settings | None = None,
) -> RequestContext:
    """Derive RequestContext strictly from auth headers (never from body)."""
    cfg = settings or get_settings()
    rid = (request_id or "").strip() or f"req-{uuid.uuid4().hex[:12]}"
    now_iso = datetime.now(timezone.utc).isoformat()

    bearer = _extract_bearer_token(authorization)
    token = bearer or (x_demo_token.strip() if x_demo_token else None)
    if not token:
        raise AuthError("Missing Authorization Bearer token or X-Demo-Token header")

    # 1. Seeded demo tokens (allowed in development/test or when APP_ENV != production)
    demo = SEEDED_DEMO_TOKENS.get(token)
    if demo is not None:
        if cfg.APP_ENV == "production":
            raise AuthError("Demo tokens are disabled in production")
        return RequestContext(
            request_id=rid,
            user_id=demo.user_id,
            tenant_id=demo.tenant_id,
            session_id=demo.session_id,
            thread_id=thread_id,
            role=demo.role,
            locale=locale or demo.locale,
            timezone=demo.timezone,
            auth_source="demo_session",
            issued_at=now_iso,
        )

    # 2. Internal service token (A2A / Guardian internal calls)
    if cfg.A2A_SHARED_SECRET and hmac.compare_digest(token, cfg.A2A_SHARED_SECRET):
        return RequestContext(
            request_id=rid,
            user_id="svc-internal",
            tenant_id="tenant-a",
            session_id=f"sess-svc-{rid}",
            thread_id=thread_id,
            role="service",
            locale=locale or "vi-VN",
            timezone="Asia/Ho_Chi_Minh",
            auth_source="service_token",
            issued_at=now_iso,
        )

    # 3. Supabase HS256 JWT verification when SUPABASE_JWT_SECRET is configured
    jwt_secret = cfg.SUPABASE_JWT_SECRET.strip()
    if jwt_secret:
        claims = verify_hs256_jwt(token, jwt_secret)
        sub = str(claims.get("sub") or "").strip()
        if not sub:
            raise AuthError("JWT missing required 'sub' claim")
        app_meta = claims.get("app_metadata") if isinstance(claims.get("app_metadata"), dict) else {}
        user_meta = claims.get("user_metadata") if isinstance(claims.get("user_metadata"), dict) else {}
        tenant_id = str(
            claims.get("tenant_id")
            or app_meta.get("tenant_id")
            or user_meta.get("tenant_id")
            or ""
        ).strip()
        if not tenant_id:
            raise AuthError("JWT missing required 'tenant_id' claim")
        session_id = str(claims.get("session_id") or claims.get("jti") or f"sess-{sub}")
        return RequestContext(
            request_id=rid,
            user_id=sub,
            tenant_id=tenant_id,
            session_id=session_id,
            thread_id=thread_id,
            role=_role_from_claims(claims),
            locale=locale or str(user_meta.get("locale") or "vi-VN"),
            timezone=str(user_meta.get("timezone") or "Asia/Ho_Chi_Minh"),
            auth_source="supabase_jwt",
            issued_at=now_iso,
        )

    raise AuthError("Invalid or unrecognized authentication token")


async def get_request_context(
    request: Request,
    authorization: Annotated[str | None, Header(alias="Authorization")] = None,
    x_demo_token: Annotated[str | None, Header(alias="X-Demo-Token")] = None,
    x_request_id: Annotated[str | None, Header(alias="X-Request-Id")] = None,
    x_thread_id: Annotated[str | None, Header(alias="X-Thread-Id")] = None,
    accept_language: Annotated[str | None, Header(alias="Accept-Language")] = None,
) -> RequestContext:
    """FastAPI dependency deriving RequestContext from headers and storing on request.state."""
    locale = None
    if accept_language:
        first_lang = accept_language.split(",")[0].strip()
        if len(first_lang) >= 2:
            locale = first_lang

    ctx = resolve_request_context(
        authorization=authorization,
        x_demo_token=x_demo_token,
        request_id=x_request_id,
        thread_id=x_thread_id,
        locale=locale,
    )
    request.state.context = ctx
    return ctx
