"""Versioned cache over Redis (redis.asyncio) with automatic in-memory fallback.

Key format:
    tp:{ns}:{tenant_id}:{scope}:{locale}:cv{corpus_v}:mv{model_v}:pv{prompt_v}:rv{retriever_v}:{hash}

Hard safety rules (T21 / US14):
- Refuses to cache financial, payment, approval, risk verdict, or auth state.
- Redis outage degrades transparently to an in-memory TTL cache without bypassing ACL.
- Supports bump_version and invalidate_scope on document delete, memory delete, and logout.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
import time
from dataclasses import dataclass
from typing import Any

from app.storage.base import CachePolicyError

try:
    import redis.asyncio as aioredis
except ImportError:  # pragma: no cover - optional at import time
    aioredis = None  # type: ignore[assignment]


DEFAULT_TTLS: dict[str, int] = {
    "retrieval": 300,
    "faq": 900,
    "tavily": 180,
    "embedding": 900,
}

FORBIDDEN_NAMESPACES: frozenset[str] = frozenset(
    {
        "finance",
        "budget",
        "ledger",
        "payment",
        "payments",
        "approval",
        "approvals",
        "guardian",
        "risk",
        "auth",
        "session",
        "token",
        "checkout",
    }
)

_FORBIDDEN_TOKEN_RE = re.compile(
    r"(^|[:_\-.])(finance|budget|ledger|payment|approval|guardian|risk_verdict|auth|session|token|checkout)([:_\-.]|$)",
    re.IGNORECASE,
)

_SAFE_SEGMENT_RE = re.compile(r"[^a-zA-Z0-9_.-]+")


def _sanitize_segment(raw: str) -> str:
    cleaned = _SAFE_SEGMENT_RE.sub("_", raw.strip())
    return cleaned or "default"


def hash_cache_payload(payload: Any) -> str:
    """Return a deterministic short SHA-256 hex digest for cache keys."""
    if isinstance(payload, str):
        normalized = " ".join(payload.strip().lower().split())
    else:
        normalized = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:24]


@dataclass
class CacheVersions:
    """Version counters included in every cache key."""

    corpus_v: int = 1
    model_v: int = 1
    prompt_v: int = 1
    retriever_v: int = 1


class _InMemoryTTLCache:
    """Process-local TTL cache used when Redis is not configured or unavailable."""

    def __init__(self) -> None:
        self._store: dict[str, tuple[float, str]] = {}

    def get(self, key: str) -> str | None:
        entry = self._store.get(key)
        if entry is None:
            return None
        expires_at, value = entry
        if time.monotonic() >= expires_at:
            self._store.pop(key, None)
            return None
        return value

    def set(self, key: str, value: str, ttl_seconds: int) -> None:
        self._store[key] = (time.monotonic() + max(ttl_seconds, 1), value)

    def delete_prefix(self, prefix: str) -> int:
        keys = [k for k in self._store if k.startswith(prefix)]
        for k in keys:
            self._store.pop(k, None)
        return len(keys)

    def delete_matching(self, tenant_id: str, scope: str | None = None) -> int:
        token_tenant = f":{_sanitize_segment(tenant_id)}:"
        token_scope = f":{_sanitize_segment(scope)}:" if scope else None
        keys = [
            k
            for k in self._store
            if token_tenant in k and (token_scope is None or token_scope in k)
        ]
        for k in keys:
            self._store.pop(k, None)
        return len(keys)


class VersionedCache:
    """Tenant/scope/version-isolated cache with Redis + automatic memory fallback."""

    def __init__(
        self,
        redis_url: str | None = None,
        *,
        redis_client: Any | None = None,
        backend: str | None = None,
        default_ttls: dict[str, int] | None = None,
    ) -> None:
        self._redis_url = (redis_url or "").strip()
        self._redis = redis_client
        self.backend = backend or ("redis" if self._redis_url else "memory")
        self._redis_disabled = False
        self._memory = _InMemoryTTLCache()
        self._ttls = {**DEFAULT_TTLS, **(default_ttls or {})}
        # Versions keyed by (tenant_id, scope_or_global)
        self._versions: dict[tuple[str, str], CacheVersions] = {}
        self.metrics: dict[str, int] = {
            "hits": 0,
            "misses": 0,
            "sets": 0,
            "redis_fallbacks": 0,
            "invalidations": 0,
            "policy_rejections": 0,
        }

    def _assert_cacheable(self, ns: str, scope: str) -> None:
        ns_lower = ns.strip().lower()
        if ns_lower in FORBIDDEN_NAMESPACES or _FORBIDDEN_TOKEN_RE.search(ns_lower):
            self.metrics["policy_rejections"] += 1
            raise CachePolicyError(
                f"Caching forbidden for namespace {ns!r}; authoritative state must never be cached",
                details={"namespace": ns},
            )
        if _FORBIDDEN_TOKEN_RE.search(scope):
            self.metrics["policy_rejections"] += 1
            raise CachePolicyError(
                f"Caching forbidden for scope {scope!r}; financial/auth/approval state cannot be cached",
                details={"scope": scope},
            )

    def get_versions(self, tenant_id: str, scope: str = "*") -> CacheVersions:
        """Return current version counters for (tenant_id, scope)."""
        tenant_key = (tenant_id, "*")
        scope_key = (tenant_id, scope)
        base = self._versions.get(tenant_key, CacheVersions())
        scoped = self._versions.get(scope_key)
        if scoped is None:
            return CacheVersions(
                corpus_v=base.corpus_v,
                model_v=base.model_v,
                prompt_v=base.prompt_v,
                retriever_v=base.retriever_v,
            )
        return CacheVersions(
            corpus_v=max(base.corpus_v, scoped.corpus_v),
            model_v=max(base.model_v, scoped.model_v),
            prompt_v=max(base.prompt_v, scoped.prompt_v),
            retriever_v=max(base.retriever_v, scoped.retriever_v),
        )

    def build_key(
        self,
        *,
        ns: str,
        tenant_id: str,
        scope: str,
        locale: str,
        payload_or_hash: Any,
        versions: CacheVersions | None = None,
    ) -> str:
        """Build strict versioned key:
        tp:{ns}:{tenant_id}:{scope}:{locale}:cv{corpus_v}:mv{model_v}:pv{prompt_v}:rv{retriever_v}:{hash}
        """
        self._assert_cacheable(ns, scope)
        ver = versions or self.get_versions(tenant_id, scope)
        if isinstance(payload_or_hash, str) and re.fullmatch(r"[0-9a-f]{16,64}", payload_or_hash):
            digest = payload_or_hash
        else:
            digest = hash_cache_payload(payload_or_hash)
        return (
            f"tp:{_sanitize_segment(ns)}:"
            f"{_sanitize_segment(tenant_id)}:"
            f"{_sanitize_segment(scope)}:"
            f"{_sanitize_segment(locale)}:"
            f"cv{ver.corpus_v}:mv{ver.model_v}:pv{ver.prompt_v}:rv{ver.retriever_v}:{digest}"
        )

    def ttl_for(self, ns: str, ttl_seconds: int | None = None) -> int:
        if ttl_seconds is not None:
            return max(int(ttl_seconds), 1)
        return self._ttls.get(ns.strip().lower(), 300)

    async def _get_redis(self) -> Any | None:
        if self._redis_disabled:
            return None
        if self._redis is not None:
            return self._redis
        if not self._redis_url or aioredis is None:
            return None
        try:
            self._redis = aioredis.from_url(
                self._redis_url,
                encoding="utf-8",
                decode_responses=True,
                socket_connect_timeout=2.0,
                socket_timeout=2.0,
            )
            return self._redis
        except Exception:
            self.metrics["redis_fallbacks"] += 1
            self._redis_disabled = True
            return None

    async def health_check(self) -> bool:
        """Verify configured Redis with a bounded ping; memory fallback is not Redis health."""
        if not self._redis_url or self._redis_disabled:
            return False
        client = await self._get_redis()
        if client is None:
            return False
        try:
            return bool(await asyncio.wait_for(client.ping(), timeout=0.5))
        except Exception:
            self.metrics["redis_fallbacks"] += 1
            self._redis_disabled = True
            await self.close()
            return False

    async def get(
        self,
        *,
        ns: str,
        tenant_id: str,
        scope: str,
        locale: str,
        payload_or_hash: Any,
        versions: CacheVersions | None = None,
    ) -> Any | None:
        """Fetch cached JSON value or None on miss; falls back to memory on Redis failure."""
        key = self.build_key(
            ns=ns,
            tenant_id=tenant_id,
            scope=scope,
            locale=locale,
            payload_or_hash=payload_or_hash,
            versions=versions,
        )
        raw: str | None = None
        client = await self._get_redis()
        if client is not None:
            try:
                raw = await client.get(key)
            except Exception:
                self.metrics["redis_fallbacks"] += 1
                raw = self._memory.get(key)
        else:
            raw = self._memory.get(key)

        if raw is None:
            self.metrics["misses"] += 1
            return None
        self.metrics["hits"] += 1
        try:
            return json.loads(raw)
        except Exception:
            self.metrics["misses"] += 1
            return None

    async def set(
        self,
        *,
        ns: str,
        tenant_id: str,
        scope: str,
        locale: str,
        payload_or_hash: Any,
        value: Any,
        ttl_seconds: int | None = None,
        versions: CacheVersions | None = None,
    ) -> str:
        """Store JSON-serializable value with policy enforcement and TTL."""
        key = self.build_key(
            ns=ns,
            tenant_id=tenant_id,
            scope=scope,
            locale=locale,
            payload_or_hash=payload_or_hash,
            versions=versions,
        )
        ttl = self.ttl_for(ns, ttl_seconds)
        serialized = json.dumps(value, ensure_ascii=False, default=str)

        # Always keep memory fallback warm, and write to Redis when available
        self._memory.set(key, serialized, ttl)
        client = await self._get_redis()
        if client is not None:
            try:
                await client.set(key, serialized, ex=ttl)
            except Exception:
                self.metrics["redis_fallbacks"] += 1

        self.metrics["sets"] += 1
        return key

    async def bump_version(
        self,
        tenant_id: str,
        *,
        scope: str = "*",
        version_field: str = "corpus_v",
    ) -> CacheVersions:
        """Increment corpus/model/prompt/retriever version so stale keys become unreachable."""
        key = (tenant_id, scope)
        cur = self._versions.get(key)
        if cur is None:
            base = self.get_versions(tenant_id, scope)
            cur = CacheVersions(
                corpus_v=base.corpus_v,
                model_v=base.model_v,
                prompt_v=base.prompt_v,
                retriever_v=base.retriever_v,
            )
        if version_field not in {"corpus_v", "model_v", "prompt_v", "retriever_v"}:
            raise ValueError(f"Unsupported version_field: {version_field!r}")
        setattr(cur, version_field, getattr(cur, version_field) + 1)
        self._versions[key] = cur
        self.metrics["invalidations"] += 1
        return cur

    async def invalidate_scope(
        self,
        tenant_id: str,
        *,
        scope: str | None = None,
        bump_corpus: bool = True,
    ) -> int:
        """Invalidate all cached entries for a tenant/scope (used on delete & logout)."""
        if bump_corpus:
            await self.bump_version(
                tenant_id, scope=scope or "*", version_field="corpus_v"
            )
        removed = self._memory.delete_matching(tenant_id, scope)
        client = await self._get_redis()
        if client is not None:
            pattern = (
                f"tp:*:{_sanitize_segment(tenant_id)}:{_sanitize_segment(scope)}:*"
                if scope
                else f"tp:*:{_sanitize_segment(tenant_id)}:*"
            )
            try:
                keys: list[str] = []
                async for k in client.scan_iter(match=pattern, count=200):
                    keys.append(k)
                if keys:
                    removed += int(await client.delete(*keys))
            except Exception:
                self.metrics["redis_fallbacks"] += 1
        self.metrics["invalidations"] += 1
        return removed

    async def close(self) -> None:
        if self._redis is not None:
            try:
                await self._redis.aclose()
            except Exception:
                pass
            self._redis = None
