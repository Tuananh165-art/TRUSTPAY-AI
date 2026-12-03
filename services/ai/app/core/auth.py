"""Server-derived RequestContext authentication (demo tokens + Supabase HS256 JWT).

NEVER reads identity, tenant, or role from request body.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import math
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Annotated, Any, Literal
from urllib.parse import urlsplit

import httpx
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa, utils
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
_JWKS_CACHE: dict[str, tuple[float, dict[str, dict[str, Any]]]] = {}
_JWKS_REFRESHED_AT: dict[str, float] = {}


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


async def _fetch_supabase_jwks(url: str) -> tuple[dict[str, Any], int]:
    async with httpx.AsyncClient(timeout=3.0, follow_redirects=False) as client:
        response = await client.get(url)
        response.raise_for_status()
    try:
        payload = response.json()
    except ValueError as exc:
        raise AuthError("Invalid Supabase signing key set") from exc
    if not isinstance(payload, dict) or not isinstance(payload.get("keys"), list):
        raise AuthError("Invalid Supabase signing key set")
    cache_control = response.headers.get("cache-control", "")
    ttl = 600
    for directive in cache_control.split(","):
        key, _, value = directive.strip().partition("=")
        if key.lower() == "max-age" and value.isdigit():
            ttl = min(int(value), 600)
    return payload, ttl


async def _get_supabase_jwks(url: str, *, refresh: bool = False) -> dict[str, dict[str, Any]]:
    now = time.monotonic()
    cached = _JWKS_CACHE.get(url)
    if cached and cached[0] > now:
        if not refresh:
            return cached[1]
        if _JWKS_REFRESHED_AT.get(url, 0) > now - 30:
            return cached[1]
    if refresh:
        _JWKS_REFRESHED_AT[url] = now
    payload, ttl = await _fetch_supabase_jwks(url)
    keys = {
        key["kid"]: key
        for key in payload["keys"]
        if isinstance(key, dict) and isinstance(key.get("kid"), str)
    }
    if not keys:
        raise AuthError("No usable Supabase signing keys")
    _JWKS_CACHE[url] = (time.monotonic() + max(ttl, 1), keys)
    return keys


async def verify_supabase_jwt(token: str, settings: Settings) -> dict[str, Any]:
    """Verify hosted Supabase JWTs against the project's rotating public JWKS."""
    base_url = settings.SUPABASE_URL.strip().rstrip("/")
    parsed_url = urlsplit(base_url)
    if (
        parsed_url.scheme != "https"
        or not parsed_url.hostname
        or parsed_url.username
        or parsed_url.password
        or parsed_url.path not in ("", "/")
        or parsed_url.query
        or parsed_url.fragment
    ):
        raise AuthError("Hosted authentication requires a valid HTTPS Supabase URL")

    parts = token.split(".")
    if len(parts) != 3:
        raise AuthError("Malformed JWT token")
    try:
        header = json.loads(_b64url_decode(parts[0]).decode("utf-8"))
        claims = json.loads(_b64url_decode(parts[1]).decode("utf-8"))
        signature = _b64url_decode(parts[2])
    except Exception as exc:
        raise AuthError("Invalid JWT encoding") from exc
    algorithm = header.get("alg")
    kid = header.get("kid")
    if algorithm not in {"RS256", "ES256"} or not isinstance(kid, str) or not kid:
        raise AuthError("Unsupported JWT signing key")

    issuer = f"{base_url}/auth/v1"
    jwks_url = f"{issuer}/.well-known/jwks.json"
    try:
        keys = await _get_supabase_jwks(jwks_url)
        if kid not in keys:
            keys = await _get_supabase_jwks(jwks_url, refresh=True)
    except httpx.HTTPError as exc:
        raise AuthError("Supabase signing keys are unavailable") from exc
    jwk = keys.get(kid)
    if jwk is None:
        raise AuthError("Unknown JWT signing key")
    key_ops = jwk.get("key_ops")
    if (
        jwk.get("use", "sig") != "sig"
        or jwk.get("alg", algorithm) != algorithm
        or key_ops is not None
        and (not isinstance(key_ops, list) or "verify" not in key_ops)
    ):
        raise AuthError("JWT signing key is not authorized for verification")

    signing_input = f"{parts[0]}.{parts[1]}".encode("ascii")
    try:
        if algorithm == "RS256" and jwk.get("kty") == "RSA":
            public_key = rsa.RSAPublicNumbers(
                int.from_bytes(_b64url_decode(jwk["e"]), "big"),
                int.from_bytes(_b64url_decode(jwk["n"]), "big"),
            ).public_key()
            public_key.verify(signature, signing_input, padding.PKCS1v15(), hashes.SHA256())
        elif algorithm == "ES256" and jwk.get("kty") == "EC" and jwk.get("crv") == "P-256":
            public_key = ec.EllipticCurvePublicNumbers(
                int.from_bytes(_b64url_decode(jwk["x"]), "big"),
                int.from_bytes(_b64url_decode(jwk["y"]), "big"),
                ec.SECP256R1(),
            ).public_key()
            if len(signature) != 64:
                raise AuthError("Invalid JWT signature")
            der_signature = utils.encode_dss_signature(
                int.from_bytes(signature[:32], "big"),
                int.from_bytes(signature[32:], "big"),
            )
            public_key.verify(der_signature, signing_input, ec.ECDSA(hashes.SHA256()))
        else:
            raise AuthError("JWT algorithm does not match signing key")
    except (InvalidSignature, KeyError, TypeError, ValueError) as exc:
        raise AuthError("Invalid JWT signature") from exc

    now = int(time.time())
    exp = claims.get("exp")
    aud = claims.get("aud")
    if (
        not isinstance(exp, (int, float))
        or isinstance(exp, bool)
        or isinstance(exp, float) and not math.isfinite(exp)
        or exp <= now
        or claims.get("iss") != issuer
        or not (aud == "authenticated" or isinstance(aud, list) and "authenticated" in aud)
    ):
        raise AuthError("Invalid or expired Supabase JWT claims")
    nbf = claims.get("nbf")
    if nbf is not None and (
        not isinstance(nbf, (int, float))
        or isinstance(nbf, bool)
        or isinstance(nbf, float) and not math.isfinite(nbf)
        or nbf > now
    ):
        raise AuthError("JWT token not yet valid")
    return claims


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

    # 1. Seeded demo tokens are restricted to local development and test profiles.
    demo = SEEDED_DEMO_TOKENS.get(token)
    if demo is not None:
        if cfg.APP_ENV not in {"development", "test"}:
            raise AuthError("Demo tokens are disabled outside local profiles")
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

    # Legacy shared-secret JWTs are only supported by local profiles.
    jwt_secret = cfg.SUPABASE_JWT_SECRET.strip()
    if jwt_secret:
        if cfg.APP_ENV not in {"development", "test"}:
            raise AuthError("Hosted JWTs must be verified with Supabase JWKS")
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

    cfg = getattr(request.app.state, "settings", None) or get_settings()
    bearer = _extract_bearer_token(authorization)
    token = bearer or (x_demo_token.strip() if x_demo_token else None)
    if not token:
        raise AuthError("Missing Authorization Bearer token or X-Demo-Token header")

    use_hosted_jwt = (
        token not in SEEDED_DEMO_TOKENS
        and not hmac.compare_digest(token, cfg.A2A_SHARED_SECRET)
        and (cfg.APP_ENV in {"staging", "production"} or (cfg.SUPABASE_URL and not cfg.SUPABASE_JWT_SECRET))
    )
    if use_hosted_jwt:
        if token in SEEDED_DEMO_TOKENS:
            raise AuthError("Demo tokens are disabled outside local profiles")
        claims = await verify_supabase_jwt(token, cfg)
        user_id = str(claims.get("sub") or "").strip()
        app_meta = claims.get("app_metadata") if isinstance(claims.get("app_metadata"), dict) else {}
        tenant_id = str(app_meta.get("tenant_id") or "").strip()
        if not user_id or not tenant_id:
            raise AuthError("Hosted JWT is missing a verified user or tenant")
        repo = getattr(request.app.state, "repo", None)
        if repo is None:
            raise AuthError("Active tenant membership could not be verified")
        try:
            membership = await repo.get_membership(tenant_id, user_id)
        except Exception as exc:
            raise AuthError("Active tenant membership could not be verified") from exc
        role = getattr(membership, "role", None)
        if (
            getattr(membership, "tenant_id", None) != tenant_id
            or getattr(membership, "user_id", None) != user_id
            or getattr(membership, "status", None) != "active"
            or role not in {
            "personal",
            "merchant",
            "reviewer",
            }
        ):
            raise AuthError("Active tenant membership could not be verified")
        user_meta = claims.get("user_metadata") if isinstance(claims.get("user_metadata"), dict) else {}
        ctx = RequestContext(
            request_id=(x_request_id or "").strip() or f"req-{uuid.uuid4().hex[:12]}",
            user_id=user_id,
            tenant_id=tenant_id,
            session_id=str(claims.get("session_id") or claims.get("jti") or f"sess-{user_id}"),
            thread_id=x_thread_id,
            role=role,
            locale=locale or str(user_meta.get("locale") or "vi-VN"),
            timezone=str(user_meta.get("timezone") or "Asia/Ho_Chi_Minh"),
            auth_source="supabase_jwt",
            issued_at=datetime.now(timezone.utc).isoformat(),
        )
    else:
        ctx = resolve_request_context(
            authorization=authorization,
            x_demo_token=x_demo_token,
            request_id=x_request_id,
            thread_id=x_thread_id,
            locale=locale,
            settings=cfg,
        )
    request.state.context = ctx
    return ctx
