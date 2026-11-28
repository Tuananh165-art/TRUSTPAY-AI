"""Short-lived HMAC-SHA256 A2A service tokens and SSRF peer allowlist validation (T08)."""

from __future__ import annotations

import base64
import hashlib
import hmac
import ipaddress
import json
import socket
import time
import uuid
from typing import Sequence
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict, Field

from app.core.config import get_settings
from app.core.errors import AuthError, ForbiddenError

DEFAULT_A2A_ISSUER = "trustpay-orchestrator"
DEFAULT_A2A_AUDIENCE = "sales-agent"
DEFAULT_A2A_SCOPE = "merchant_catalog_quote"
ALLOWED_A2A_ISSUERS = frozenset({"trustpay-orchestrator", "trustpay-ai"})
_METADATA_HOSTNAMES = frozenset(
    {
        "metadata",
        "metadata.google.internal",
        "metadata.azure.internal",
        "169.254.169.254",
    }
)


class UntrustedPeerError(ForbiddenError):
    """Raised when an A2A peer URL or AgentCard endpoint violates SSRF/allowlist rules (T08)."""

    code = "UNTRUSTED_A2A_PEER"


class A2AServiceClaims(BaseModel):
    """Verified claims extracted from a short-lived HMAC-SHA256 A2A service token."""

    model_config = ConfigDict(extra="forbid")

    iss: str = Field(min_length=1)
    sub: str = Field(min_length=1)
    aud: str = Field(min_length=1)
    scope: str = Field(min_length=1)
    tenant_id: str = Field(min_length=1)
    request_id: str = Field(min_length=1)
    iat: int
    exp: int
    jti: str = Field(min_length=1)


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(segment: str) -> bytes:
    padding = "=" * (-len(segment) % 4)
    return base64.urlsafe_b64decode(segment + padding)


def _resolve_secret(secret: str | None) -> str:
    resolved = (secret if secret is not None else get_settings().A2A_SHARED_SECRET).strip()
    if not resolved:
        raise AuthError("A2A_SHARED_SECRET is not configured")
    return resolved


def mint_a2a_service_token(
    *,
    tenant_id: str,
    request_id: str | None = None,
    secret: str | None = None,
    ttl_seconds: int = 60,
    iss: str = DEFAULT_A2A_ISSUER,
    sub: str = "svc-orchestrator",
    aud: str = DEFAULT_A2A_AUDIENCE,
    scope: str = DEFAULT_A2A_SCOPE,
    now_ts: int | None = None,
) -> str:
    """Mint a short-lived HMAC-SHA256 signed service token for A2A peer calls."""
    clean_tenant = tenant_id.strip()
    if not clean_tenant:
        raise AuthError("tenant_id is required to mint an A2A service token")
    if ttl_seconds < 1 or ttl_seconds > 300:
        raise ValueError("ttl_seconds must be between 1 and 300 for short-lived A2A tokens")

    signing_secret = _resolve_secret(secret)
    issued_at = int(now_ts if now_ts is not None else time.time())
    rid = (request_id or "").strip() or f"req-{uuid.uuid4().hex[:12]}"

    header = {"alg": "HS256", "typ": "A2A+JWT"}
    claims = A2AServiceClaims(
        iss=iss.strip(),
        sub=sub.strip(),
        aud=aud.strip(),
        scope=scope.strip(),
        tenant_id=clean_tenant,
        request_id=rid,
        iat=issued_at,
        exp=issued_at + ttl_seconds,
        jti=f"a2a-{uuid.uuid4().hex[:16]}",
    )

    header_b64 = _b64url_encode(
        json.dumps(header, separators=(",", ":"), sort_keys=True).encode("utf-8")
    )
    payload_b64 = _b64url_encode(
        json.dumps(claims.model_dump(mode="json"), separators=(",", ":"), sort_keys=True).encode(
            "utf-8"
        )
    )
    signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
    sig = hmac.new(signing_secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
    return f"{header_b64}.{payload_b64}.{_b64url_encode(sig)}"


def extract_bearer_token(authorization: str | None) -> str:
    """Extract a Bearer token from an Authorization header or raise AuthError."""
    if not authorization or not authorization.strip():
        raise AuthError("Missing Authorization header")
    parts = authorization.strip().split(None, 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        raise AuthError("Authorization header must use Bearer scheme")
    token = parts[1].strip()
    if not token:
        raise AuthError("Empty Bearer token")
    return token


def verify_a2a_service_token(
    token: str,
    *,
    secret: str | None = None,
    expected_aud: str = DEFAULT_A2A_AUDIENCE,
    expected_scope: str = DEFAULT_A2A_SCOPE,
    expected_tenant_id: str | None = None,
    allowed_issuers: set[str] | frozenset[str] | None = None,
    now_ts: int | None = None,
) -> A2AServiceClaims:
    """Verify an HMAC-SHA256 A2A service token's signature, expiry, issuer, audience, scope, and tenant."""
    if not token or not isinstance(token, str):
        raise AuthError("Missing A2A service token")

    parts = token.strip().split(".")
    if len(parts) != 3:
        raise AuthError("Malformed A2A service token")

    header_b64, payload_b64, sig_b64 = parts
    try:
        header = json.loads(_b64url_decode(header_b64).decode("utf-8"))
        payload = json.loads(_b64url_decode(payload_b64).decode("utf-8"))
        provided_sig = _b64url_decode(sig_b64)
    except Exception as exc:
        raise AuthError("Invalid A2A service token encoding") from exc

    if header.get("alg") != "HS256":
        raise AuthError("Unsupported A2A service token algorithm")

    signing_secret = _resolve_secret(secret)
    signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
    expected_sig = hmac.new(
        signing_secret.encode("utf-8"), signing_input, hashlib.sha256
    ).digest()
    if not hmac.compare_digest(provided_sig, expected_sig):
        raise AuthError("Invalid A2A service token signature")

    try:
        claims = A2AServiceClaims.model_validate(payload)
    except Exception as exc:
        raise AuthError("Malformed A2A service token claims") from exc

    now = int(now_ts if now_ts is not None else time.time())
    if claims.exp < now:
        raise AuthError("Expired A2A service token")
    if claims.iat > now + 30:
        raise AuthError("A2A service token issued in the future")

    issuers = allowed_issuers if allowed_issuers is not None else ALLOWED_A2A_ISSUERS
    if claims.iss not in issuers:
        raise AuthError(f"Untrusted A2A token issuer: {claims.iss}")
    if claims.aud != expected_aud:
        raise AuthError(f"Invalid A2A token audience: {claims.aud}")

    granted_scopes = set(claims.scope.split())
    if expected_scope not in granted_scopes:
        raise AuthError(f"A2A token missing required scope '{expected_scope}'")

    if expected_tenant_id is not None and claims.tenant_id != expected_tenant_id:
        raise ForbiddenError(
            "A2A service token tenant mismatch",
            code="FORBIDDEN_TENANT_ACCESS",
            details={"expected_tenant": expected_tenant_id},
        )

    return claims


def _normalize_origin(raw_url: str) -> tuple[str, str, int, str]:
    parsed = urlparse(raw_url.strip())
    scheme = parsed.scheme.lower()
    if scheme not in {"http", "https"}:
        raise UntrustedPeerError(f"Unsupported A2A peer scheme: {parsed.scheme!r}")
    if parsed.username or parsed.password:
        raise UntrustedPeerError("A2A peer URL must not embed credentials")
    if not parsed.hostname:
        raise UntrustedPeerError("A2A peer URL missing hostname")

    host = parsed.hostname.lower().rstrip(".")
    try:
        port = parsed.port
    except ValueError as exc:
        raise UntrustedPeerError("Invalid port in A2A peer URL") from exc
    if port is None:
        port = 443 if scheme == "https" else 80

    netloc = f"[{host}]:{port}" if ":" in host else f"{host}:{port}"
    clean_path = parsed.path.rstrip("/")
    normalized = f"{scheme}://{netloc}{clean_path}"
    return scheme, host, port, normalized


def _is_link_local_or_metadata_ip(ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if ip_obj.is_link_local:
        return True
    # AWS/GCP/Azure link-local metadata IPv6 or IPv4-mapped IPv6
    if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped is not None:
        return ip_obj.ipv4_mapped.is_link_local
    return False


def _is_non_public_ip(ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    return (
        ip_obj.is_private
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_reserved
        or ip_obj.is_multicast
        or ip_obj.is_unspecified
    )


def validate_trusted_peer_url(
    url: str,
    allowed_peers: Sequence[str] | None = None,
) -> str:
    """Validate an A2A peer or AgentCard URL against A2A_TRUSTED_PEERS and block SSRF targets (T08).

    Rules:
    - Rejects non-HTTP(S), credentialed URLs, query/fragment injection on peer endpoints, and metadata hosts.
    - Always rejects link-local / cloud metadata IPs (`169.254.*`, `fe80::/10`).
    - Rejects private/loopback IPs (`10.*`, `172.16-31.*`, `192.168.*`, `127.*`, `::1`) unless the exact
      `(scheme, host, port)` origin is explicitly pinned in `allowed_peers`.
    - Rejects any host/port/scheme whose exact origin is not present in `allowed_peers`.
    """
    if not url or not isinstance(url, str):
        raise UntrustedPeerError("Empty A2A peer URL")

    parsed = urlparse(url.strip())
    if parsed.query or parsed.fragment:
        raise UntrustedPeerError("A2A peer URL must not contain query parameters or fragments")

    scheme, host, port, normalized = _normalize_origin(url)
    if host in _METADATA_HOSTNAMES:
        raise UntrustedPeerError(f"Blocked metadata host in A2A peer URL: {host}")

    peers = list(allowed_peers) if allowed_peers is not None else get_settings().trusted_peers_list
    if not peers:
        raise UntrustedPeerError("No A2A_TRUSTED_PEERS allowlist entries configured")

    pinned_origins: set[tuple[str, str, int]] = set()
    for peer in peers:
        try:
            p_scheme, p_host, p_port, _ = _normalize_origin(peer)
            pinned_origins.add((p_scheme, p_host, p_port))
        except UntrustedPeerError:
            continue

    # Always block link-local / cloud metadata IP literals even if misconfigured
    ip_literal: ipaddress.IPv4Address | ipaddress.IPv6Address | None = None
    try:
        ip_literal = ipaddress.ip_address(host)
    except ValueError:
        ip_literal = None

    if ip_literal is not None:
        if _is_link_local_or_metadata_ip(ip_literal):
            raise UntrustedPeerError(f"Blocked link-local/metadata IP in A2A peer URL: {host}")
        if (scheme, host, port) not in pinned_origins:
            if _is_non_public_ip(ip_literal):
                raise UntrustedPeerError(
                    f"Blocked non-allowlisted private/internal IP in A2A peer URL: {host}:{port}"
                )
            raise UntrustedPeerError(
                f"A2A peer origin {scheme}://{host}:{port} is not in A2A_TRUSTED_PEERS"
            )
        return normalized

    # Hostname must match an exact pinned origin (prevents DNS/subdomain tricks)
    if (scheme, host, port) not in pinned_origins:
        raise UntrustedPeerError(
            f"A2A peer origin {scheme}://{host}:{port} is not in A2A_TRUSTED_PEERS"
        )

    # Extra defense: if hostname resolves to a link-local metadata IP, reject even if pinned
    try:
        addr_infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        for info in addr_infos:
            resolved_ip_raw = str(info[4][0]).split("%", 1)[0]
            try:
                resolved_ip = ipaddress.ip_address(resolved_ip_raw)
            except ValueError:
                continue
            if _is_link_local_or_metadata_ip(resolved_ip):
                raise UntrustedPeerError(
                    f"A2A peer hostname {host} resolved to blocked link-local IP"
                )
    except OSError:
        # Offline/Docker container hostname not resolvable locally should not bypass exact allowlist,
        # nor fail unit tests validating pinned Docker service origins such as http://sales-a2a:8002.
        pass

    return normalized
