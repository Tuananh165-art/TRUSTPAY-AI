"""Tests for M1/M2 core scaffold (A01) and DeepSeek/Gemini/Mock LLM adapters (A02)."""

from __future__ import annotations

import base64
import asyncio
import hashlib
import hmac
import json
import math
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from hypothesis import given
from hypothesis import strategies as st
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa, utils

from app.core import auth
from app.core.auth import get_request_context, resolve_request_context
from app.core.config import Settings
from app.core.contracts import (
    PaymentProposal,
    RequestContext,
    compute_canonical_terms_hash,
    validate_against_schema,
)
from app.core.errors import AppError, AuthError, register_exception_handlers
from app.core.money import MAX_SAFE_VND, parse_vnd_strict, parse_vnd_text, validate_vnd
from app.core.redaction import REDACTED, REDACTED_MEDIA, redact_string, redact_value
from app.core.telemetry import TelemetryCollector, langsmith_trace_context
from app.llm.base import TextGenerationResult
from app.llm.deepseek import DeepSeekAdapter
from app.llm.factory import create_llm_bundle
from app.llm.gemini import (
    GeminiDecisionRouter,
    GeminiEmbeddingAdapter,
    GeminiJudgeAdapter,
)
from app.llm.mock_providers import MockLLMProvider, deterministic_hash_embedding

_REPO_ROOT = Path(__file__).resolve().parents[3]
_FIXTURES_DIR = _REPO_ROOT / "packages" / "contracts" / "fixtures"


def _make_hs256_jwt(payload: dict[str, object], secret: str) -> str:
    header = {"alg": "HS256", "typ": "JWT"}
    h_b64 = base64.urlsafe_b64encode(json.dumps(header).encode()).decode().rstrip("=")
    p_b64 = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")
    sig = hmac.new(secret.encode(), f"{h_b64}.{p_b64}".encode(), hashlib.sha256).digest()
    s_b64 = base64.urlsafe_b64encode(sig).decode().rstrip("=")
    return f"{h_b64}.{p_b64}.{s_b64}"


# --- A01: Config ---


def test_mock_template_is_safe() -> None:
    template = _REPO_ROOT / ".env.example"
    values = {}
    for line in template.read_text(encoding="utf-8").splitlines():
        entry = line.strip()
        if not entry or entry.startswith("#"):
            continue
        key, separator, value = entry.partition("=")
        assert separator, f"Invalid environment entry: {entry}"
        values[key] = value

    assert {
        "APP_ENV": "development",
        "PAYMENT_MODE": "mock",
        "ENABLE_LIVE_PAYMENTS": "false",
        "AI_PROVIDER_MODE": "mock",
        "STORAGE_BACKEND": "memory",
        "LANGSMITH_TRACING": "false",
    }.items() <= values.items()
    assert set(values) <= set(Settings.model_fields)
    runtime = Settings(_env_file=template)
    assert runtime.APP_ENV == "development"
    assert runtime.PAYMENT_MODE == "mock"
    assert runtime.ENABLE_LIVE_PAYMENTS is False
    assert runtime.AI_PROVIDER_MODE == "mock"
    assert runtime.STORAGE_BACKEND == "memory"
    assert runtime.LANGSMITH_TRACING is False
    assert runtime.ENABLE_TAVILY_SEARCH is False
    assert all(
        values.get(key) == ""
        for key in (
            "DEEPSEEK_API_KEY",
            "GEMINI_API_KEY",
            "TAVILY_API_KEY",
            "LANGSMITH_API_KEY",
            "DATABASE_URL",
            "REDIS_URL",
            "SUPABASE_URL",
            "SUPABASE_ANON_KEY",
            "SUPABASE_SERVICE_ROLE_KEY",
            "SUPABASE_JWT_SECRET",
        )
    )


def test_all_key_diagnostic_does_not_recommend_hosted_mode() -> None:
    diagnostic = _REPO_ROOT / "tests" / "test_all_keys.py"
    assert "AI_PROVIDER_MODE=hosted" not in diagnostic.read_text(encoding="utf-8")


def test_config_rejects_live_payments() -> None:
    cfg = Settings(ENABLE_LIVE_PAYMENTS=True, _env_file=None)
    with pytest.raises(RuntimeError, match="ENABLE_LIVE_PAYMENTS=true"):
        cfg.assert_safe_startup()


def test_reject_live_payment_mode_without_enable_flag() -> None:
    cfg = Settings(PAYMENT_MODE="live", ENABLE_LIVE_PAYMENTS=False, _env_file=None)
    with pytest.raises(RuntimeError, match="PAYMENT_MODE=live"):
        cfg.assert_safe_startup()


def test_postgres_mode_requires_dsn() -> None:
    cfg = Settings(STORAGE_BACKEND="postgres", DATABASE_URL="", _env_file=None)
    with pytest.raises(RuntimeError, match="DATABASE_URL"):
        cfg.assert_safe_startup()


def test_mock_does_not_initialize_cloud_search(monkeypatch: pytest.MonkeyPatch) -> None:
    import app.main as app_main

    def fail_if_initialized(*args: object, **kwargs: object) -> None:
        raise AssertionError("Tavily must not initialize in mock mode")

    monkeypatch.setattr(app_main, "TavilyPublicSearchTool", fail_if_initialized)
    cfg = Settings(
        AI_PROVIDER_MODE="mock",
        ENABLE_TAVILY_SEARCH=True,
        TAVILY_API_KEY="not-a-real-key",
        _env_file=None,
    )
    app_main.init_app_state(FastAPI(), cfg)


@pytest.mark.asyncio
async def test_upstash_readiness_requires_successful_ping() -> None:
    from app.api.routes_health import _readiness_payload
    from app.storage.cache import VersionedCache
    from app.storage.memory_repo import MemoryRepository

    class FakeUpstash:
        def __init__(self, healthy: bool) -> None:
            self.healthy = healthy
        async def ping(self) -> bool:
            return self.healthy
        async def aclose(self) -> None:
            pass

    settings = Settings(REDIS_URL="", _env_file=None)
    for healthy, expected in [(True, "verified:upstash_rest"), (False, "degraded:upstash_rest_unverified")]:
        cache = VersionedCache("upstash-rest", redis_client=FakeUpstash(healthy), backend="upstash_rest")
        payload = await _readiness_payload(settings, MemoryRepository(seed=True), cache)
        assert payload["dependencies"]["cache"] == expected

    incomplete = Settings(AI_PROVIDER_MODE="real", REDIS_URL="", UPSTASH_REDIS_REST_URL="https://cache.example",
                          UPSTASH_REDIS_REST_TOKEN="", _env_file=None)
    payload = await _readiness_payload(incomplete, MemoryRepository(seed=True), VersionedCache(""))
    assert payload["dependencies"]["upstash"] == "degraded:incomplete_config"
    assert payload["degraded"] is True


@pytest.mark.asyncio
async def test_readiness_reports_effective_storage_and_unverified_providers() -> None:
    from app.api.routes_health import _readiness_payload
    from app.storage.memory_repo import MemoryRepository

    class UnverifiedCache:
        checked = False
        backend = "redis"

        async def health_check(self) -> bool:
            self.checked = True
            return False

    settings = Settings(
        AI_PROVIDER_MODE="real",
        DEEPSEEK_API_KEY="configured-deepseek-placeholder",
        GEMINI_API_KEY="configured-gemini-placeholder",
        ENABLE_TAVILY_SEARCH=True,
        TAVILY_API_KEY="configured-tavily-placeholder",
        LANGSMITH_TRACING=True,
        LANGSMITH_API_KEY="configured-langsmith-placeholder",
        PAYMENT_MODE="sandbox",
        STORAGE_BACKEND="postgres",
        DATABASE_URL="postgresql://configured-placeholder/db",
        REDIS_URL="redis://configured-placeholder/0",
        _env_file=None,
    )
    cache = UnverifiedCache()
    payload = await _readiness_payload(settings, MemoryRepository(), cache)  # type: ignore[arg-type]

    assert payload["status"] == "degraded"
    assert payload["storage_backend"] == "memory"
    assert payload["storage_backend_configured"] == "postgres"
    assert payload["dependencies"]["storage"] == "degraded:configured_postgres_effective_memory"
    assert payload["dependencies"]["cache"] == "degraded:redis_unverified"
    assert payload["dependencies"]["deepseek"] == "configured_unverified"
    assert payload["dependencies"]["gemini"] == "configured_unverified"
    assert payload["dependencies"]["tavily"] == "configured_unverified"
    assert payload["dependencies"]["langsmith"] == "configured_unverified"
    assert payload["dependencies"]["guardian"] == "configured_unverified"
    assert cache.checked
    response = json.dumps(payload)
    for secret in (
        "configured-deepseek-placeholder",
        "configured-gemini-placeholder",
        "configured-tavily-placeholder",
        "configured-langsmith-placeholder",
        "postgresql://configured-placeholder/db",
        "redis://configured-placeholder/0",
    ):
        assert secret not in response


@pytest.mark.asyncio
async def test_redis_health_check_is_bounded() -> None:
    import asyncio

    from app.storage.cache import VersionedCache

    class HealthyRedis:
        async def ping(self) -> bool:
            return True

    assert await VersionedCache(
        "redis://fixture", redis_client=HealthyRedis()
    ).health_check()

    class SlowRedis:
        closed = False

        async def ping(self) -> bool:
            await asyncio.sleep(2)
            return True

        async def aclose(self) -> None:
            self.closed = True

    redis = SlowRedis()
    cache = VersionedCache("redis://fixture", redis_client=redis)
    assert await cache.health_check() is False
    assert cache._redis_disabled
    assert redis.closed


def test_config_presence_report_never_leaks_secrets() -> None:
    cfg = Settings(
        DEEPSEEK_API_KEY="sk-super-secret-value-123456",
        GEMINI_API_KEY="AIzaSySecretValue1234567890",
        _env_file=None,
    )
    report = cfg.startup_presence_report()
    serialized = json.dumps(report)
    assert "sk-super-secret" not in serialized
    assert "AIzaSySecret" not in serialized
    assert report["secrets_present"]["DEEPSEEK_API_KEY"] is True  # type: ignore[index]
    assert report["secrets_present"]["GEMINI_API_KEY"] is True  # type: ignore[index]
    assert report["secrets_present"]["TAVILY_API_KEY"] is False  # type: ignore[index]


# --- A01: Auth ---


def test_auth_demo_tokens_and_body_isolation() -> None:
    ctx_a = resolve_request_context(
        authorization="Bearer demo-token-personal-a",
        settings=Settings(_env_file=None),
    )
    assert ctx_a.user_id == "user-a-personal"
    assert ctx_a.tenant_id == "tenant-a"
    assert ctx_a.role == "personal"

    ctx_b = resolve_request_context(
        x_demo_token="demo-token-personal-b",
        settings=Settings(_env_file=None),
    )
    assert ctx_b.user_id == "user-b-personal"
    assert ctx_b.tenant_id == "tenant-b"

    with pytest.raises(AuthError):
        resolve_request_context(settings=Settings(_env_file=None))


def test_auth_hs256_jwt_verification() -> None:
    secret = "test-jwt-secret-123"
    cfg = Settings(SUPABASE_JWT_SECRET=secret, _env_file=None)
    token = _make_hs256_jwt(
        {
            "sub": "user-jwt-1",
            "tenant_id": "tenant-a",
            "role": "reviewer",
            "exp": int(time.time()) + 300,
        },
        secret,
    )
    ctx = resolve_request_context(authorization=f"Bearer {token}", settings=cfg)
    assert ctx.user_id == "user-jwt-1"
    assert ctx.tenant_id == "tenant-a"
    assert ctx.role == "reviewer"
    assert ctx.auth_source == "supabase_jwt"

    # Tampered token must fail
    with pytest.raises(AuthError):
        resolve_request_context(authorization=f"Bearer {token}tamper", settings=cfg)


def test_upstash_is_selected_only_in_real_mode() -> None:
    from app.main import create_app
    from app.storage.upstash import UpstashRestClient
    settings = Settings(AI_PROVIDER_MODE="real", UPSTASH_REDIS_REST_URL="https://cache.example",
                        UPSTASH_REDIS_REST_TOKEN="synthetic-token", _env_file=None)
    app = create_app(settings)
    assert isinstance(app.state.cache._redis, UpstashRestClient)
    assert app.state.cache.backend == "upstash_rest"
    offline = create_app(settings.model_copy(update={"AI_PROVIDER_MODE": "mock", "REDIS_URL": ""}))
    assert offline.state.cache._redis is None
    assert offline.state.cache.backend == "memory"


def test_development_supabase_login_verifies_membership(monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = Settings(APP_ENV="development", SUPABASE_URL="https://trustpay-fixture.supabase.co", _env_file=None)

    async def verified(token: str, settings: Settings) -> dict[str, object]:
        assert token == "signed-fixture"
        return {"sub": "user-1", "app_metadata": {"tenant_id": "tenant-1"}}

    class Repo:
        async def get_membership(self, tenant_id: str, user_id: str):
            return SimpleNamespace(tenant_id=tenant_id, user_id=user_id, role="personal", status="active")

    monkeypatch.setattr(auth, "verify_supabase_jwt", verified)
    app = FastAPI()
    app.state.settings = cfg
    app.state.repo = Repo()
    register_exception_handlers(app)
    from app.api.routes_auth import router as auth_router
    app.include_router(auth_router)
    result = TestClient(app).get("/api/v1/auth/session", headers={"Authorization": "Bearer signed-fixture"})
    assert result.status_code == 200
    assert result.json()["tenant_id"] == "tenant-1"


def test_hosted_auth_requires_verified_membership(monkeypatch: pytest.MonkeyPatch) -> None:
    local_cfg = Settings(APP_ENV="staging", _env_file=None)
    with pytest.raises(AuthError):
        resolve_request_context(
            x_demo_token="demo-token-personal-a",
            settings=local_cfg,
        )

    cfg = Settings(
        APP_ENV="staging",
        SUPABASE_URL="https://trustpay-fixture.supabase.co",
        A2A_SHARED_SECRET="service-fixture-token",
        _env_file=None,
    )
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)

    def b64url(value: bytes) -> str:
        return base64.urlsafe_b64encode(value).decode().rstrip("=")

    def make_token(
        claims: dict[str, object],
        kid: str = "fixture-key",
        signing_key: rsa.RSAPrivateKey | None = None,
    ) -> str:
        header = {"alg": "RS256", "typ": "JWT", "kid": kid}
        header_segment = b64url(json.dumps(header).encode())
        payload_segment = b64url(json.dumps(claims).encode())
        signing_input = f"{header_segment}.{payload_segment}".encode()
        signature = (signing_key or private_key).sign(
            signing_input,
            padding.PKCS1v15(),
            hashes.SHA256(),
        )
        return f"{header_segment}.{payload_segment}.{b64url(signature)}"

    def jwks_for(key: rsa.RSAPrivateKey, kid: str) -> dict[str, object]:
        numbers = key.public_key().public_numbers()
        return {
            "keys": [
                {
                    "kid": kid,
                    "kty": "RSA",
                    "use": "sig",
                    "alg": "RS256",
                    "n": b64url(numbers.n.to_bytes((numbers.n.bit_length() + 7) // 8, "big")),
                    "e": b64url(numbers.e.to_bytes((numbers.e.bit_length() + 7) // 8, "big")),
                }
            ]
        }

    jwks = jwks_for(private_key, "fixture-key")
    fetch_count = 0

    async def fake_fetch(url: str) -> tuple[dict[str, object], int]:
        nonlocal fetch_count
        fetch_count += 1
        assert url == "https://trustpay-fixture.supabase.co/auth/v1/.well-known/jwks.json"
        return jwks, 600

    monkeypatch.setattr(auth, "_fetch_supabase_jwks", fake_fetch)
    auth._JWKS_CACHE.clear()
    auth._JWKS_REFRESHED_AT.clear()

    class MembershipFixture:
        status = "active"

        async def get_membership(self, tenant_id: str, user_id: str) -> SimpleNamespace:
            assert (tenant_id, user_id) == ("tenant-a", "user-jwt-1")
            return SimpleNamespace(
                tenant_id=tenant_id,
                user_id=user_id,
                status=self.status,
                role="personal",
            )

    app = FastAPI()
    app.state.settings = cfg
    membership = MembershipFixture()
    app.state.repo = membership
    register_exception_handlers(app)
    from app.api.routes_auth import router as auth_router

    app.include_router(auth_router)

    @app.get("/context")
    async def context(ctx: RequestContext = Depends(get_request_context)) -> dict[str, str]:
        return {"user_id": ctx.user_id, "tenant_id": ctx.tenant_id, "role": ctx.role}

    client = TestClient(app)
    issuer = "https://trustpay-fixture.supabase.co/auth/v1"

    demo_rejected = client.get(
        "/context",
        headers={"X-Demo-Token": "demo-token-personal-a"},
    )
    assert demo_rejected.status_code == 401
    assert fetch_count == 0

    def claims(**overrides: object) -> dict[str, object]:
        return {
            "sub": "user-jwt-1",
            "iss": issuer,
            "aud": "authenticated",
            "exp": int(time.time()) + 300,
            "app_metadata": {"tenant_id": "tenant-a"},
            "user_metadata": {"tenant_id": "tenant-b", "trustpay_role": "reviewer"},
            "role": "service_role",
            **overrides,
        }

    valid_token = make_token(claims())
    response = client.get("/context", headers={"Authorization": f"Bearer {valid_token}"})
    assert response.status_code == 200
    assert response.json() == {"user_id": "user-jwt-1", "tenant_id": "tenant-a", "role": "personal"}
    session = client.get("/api/v1/auth/session", headers={"Authorization": f"Bearer {valid_token}"})
    assert session.status_code == 200
    assert session.json() == {
        "user_id": "user-jwt-1",
        "tenant_id": "tenant-a",
        "role": "personal",
        "auth_source": "supabase_jwt",
    }

    for invalid_claims in (
        claims(iss="https://attacker.invalid/auth/v1"),
        claims(aud="anon"),
        claims(exp=int(time.time()) - 1),
        claims(exp=float("nan")),
        claims(nbf=float("nan")),
    ):
        denied = client.get(
            "/context",
            headers={"Authorization": f"Bearer {make_token(invalid_claims)}"},
        )
        assert denied.status_code == 401

    rotated_private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    jwks = jwks_for(rotated_private_key, "rotated-key")
    rotated_key_token = make_token(claims(), kid="rotated-key", signing_key=rotated_private_key)
    accepted_rotated_key = client.get(
        "/context",
        headers={"Authorization": f"Bearer {rotated_key_token}"},
    )
    assert accepted_rotated_key.status_code == 200
    assert fetch_count == 2  # cached verification plus one refresh for a rotated kid

    unknown_kid = client.get(
        "/context",
        headers={
            "Authorization": f"Bearer {make_token(claims(), kid='unknown-key', signing_key=rotated_private_key)}"
        },
    )
    assert unknown_kid.status_code == 401
    assert fetch_count == 2  # unknown kid cannot force repeated outbound JWKS refreshes

    membership.status = "revoked"
    revoked = client.get(
        "/context",
        headers={"Authorization": f"Bearer {rotated_key_token}"},
    )
    assert revoked.status_code == 401


def test_hosted_auth_accepts_es256_jwks_fixture(monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = Settings(
        APP_ENV="staging",
        SUPABASE_URL="https://trustpay-fixture.supabase.co",
        _env_file=None,
    )
    private_key = ec.generate_private_key(ec.SECP256R1())
    public_numbers = private_key.public_key().public_numbers()

    def b64url(value: bytes) -> str:
        return base64.urlsafe_b64encode(value).decode().rstrip("=")

    jwks = {
        "keys": [
            {
                "kid": "ec-fixture-key",
                "kty": "EC",
                "crv": "P-256",
                "use": "sig",
                "alg": "ES256",
                "x": b64url(public_numbers.x.to_bytes(32, "big")),
                "y": b64url(public_numbers.y.to_bytes(32, "big")),
            }
        ]
    }

    async def fake_fetch(_url: str) -> tuple[dict[str, object], int]:
        return jwks, 600

    monkeypatch.setattr(auth, "_fetch_supabase_jwks", fake_fetch)
    auth._JWKS_CACHE.clear()
    auth._JWKS_REFRESHED_AT.clear()
    header = b64url(json.dumps({"alg": "ES256", "kid": "ec-fixture-key"}).encode())
    claims = b64url(
        json.dumps(
            {
                "sub": "user-jwt-1",
                "iss": "https://trustpay-fixture.supabase.co/auth/v1",
                "aud": "authenticated",
                "exp": int(time.time()) + 300,
            }
        ).encode()
    )
    signing_input = f"{header}.{claims}".encode()
    der_signature = private_key.sign(signing_input, ec.ECDSA(hashes.SHA256()))
    r, s = utils.decode_dss_signature(der_signature)
    token = f"{header}.{claims}.{b64url(r.to_bytes(32, 'big') + s.to_bytes(32, 'big'))}"

    verified = asyncio.run(auth.verify_supabase_jwt(token, cfg))
    assert verified["sub"] == "user-jwt-1"


def test_auth_fastapi_ignores_body_identity() -> None:
    app = FastAPI()
    register_exception_handlers(app)

    @app.post("/echo")
    async def echo(
        body: dict[str, str],
        ctx: RequestContext = Depends(get_request_context),
    ) -> dict[str, str]:
        return {"ctx_user": ctx.user_id, "ctx_tenant": ctx.tenant_id, "body_user": body["user_id"]}

    client = TestClient(app)
    resp = client.post(
        "/echo",
        headers={"X-Demo-Token": "demo-token-personal-a"},
        json={"user_id": "user-b-personal", "tenant_id": "tenant-b"},
    )
    assert resp.status_code == 200
    assert resp.json()["ctx_user"] == "user-a-personal"
    assert resp.json()["ctx_tenant"] == "tenant-a"


# --- A01: Contracts & Fixtures ---


def test_contracts_validate_fixtures_and_canonical_hash() -> None:
    valid_prop_path = _FIXTURES_DIR / "valid_proposal.json"
    if valid_prop_path.exists():
        data = json.loads(valid_prop_path.read_text(encoding="utf-8"))
        prop = PaymentProposal.model_validate(data)
        validate_against_schema(prop, "payment_proposal")

    h1 = compute_canonical_terms_hash(
        proposal_id="prop-1",
        version=1,
        user_ref="user-a-personal",
        tenant_ref="tenant-a",
        order_ref="ord-1",
        merchant_ref="merchant-a",
        quote_ref="quote-1",
        quote_version=1,
        items=[
            {
                "sku": "KB-MECH-01",
                "name": "Keychron K2",
                "quantity": 1,
                "unit_price_vnd": 1200000,
                "line_total_vnd": 1200000,
            }
        ],
        subtotal_vnd=1200000,
        fee_vnd=30000,
        total_vnd=1230000,
        expires_at="2026-12-31T16:59:59Z",
    )
    h2 = compute_canonical_terms_hash(
        proposal_id="prop-1",
        version=1,
        user_ref="user-a-personal",
        tenant_ref="tenant-a",
        order_ref="ord-1",
        merchant_ref="merchant-a",
        quote_ref="quote-1",
        quote_version=1,
        items=[
            {
                "sku": "KB-MECH-01",
                "name": "Keychron K2",
                "quantity": 1,
                "unit_price_vnd": 1200000,
                "line_total_vnd": 1200000,
            }
        ],
        subtotal_vnd=1200000,
        fee_vnd=30000,
        total_vnd=1230000,
        expires_at="2026-12-31T16:59:59Z",
    )
    assert h1.startswith("sha256:")
    assert len(h1) == 71
    assert h1 == h2


# --- A01: Errors & Redaction (T23) ---


def test_errors_mask_internal_exceptions_and_secrets() -> None:
    app = FastAPI()
    register_exception_handlers(app)

    @app.get("/boom")
    async def boom() -> None:
        raise RuntimeError("db failed sk-1234567890abcdef")

    @app.get("/app-err")
    async def app_err() -> None:
        raise AppError("Failed with Bearer eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJ1In0.sig123456", status_code=400)

    client = TestClient(app, raise_server_exceptions=False)
    r1 = client.get("/boom")
    assert r1.status_code == 500
    assert "sk-123456" not in r1.text
    assert r1.json()["code"] == "INTERNAL_ERROR"

    r2 = client.get("/app-err")
    assert r2.status_code == 400
    assert "eyJ" not in r2.text
    assert "Bearer [REDACTED]" in r2.json()["message"]


def test_redaction_covers_all_t23_vectors() -> None:
    raw = {
        "api_key": "should-be-masked",
        "reasoning_content": "secret chain of thought",
        "audio_base64": "QUJD" * 50,
        "msg": (
            "Call 0912345678 or user@example.com with card 4111-2222-3333-4444 "
            "keys sk-proj-1234567890abcdef AIzaSyAbcdefghijklmnopqr "
            "tvly-1234567890ab lsv2_pt_1234567890ab"
        ),
    }
    redacted = redact_value(raw)
    assert redacted["api_key"] == REDACTED
    assert redacted["reasoning_content"] == REDACTED
    assert redacted["audio_base64"] == REDACTED_MEDIA
    msg = redacted["msg"]
    for leak in ("0912345678", "user@example.com", "4111-2222-3333-4444", "sk-proj-", "AIzaSy", "tvly-", "lsv2_"):
        assert leak not in msg
    assert "data:audio/wav;base64," not in redact_string("data:audio/wav;base64," + "A" * 64)


# --- A01: Money & VN Parser ---


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("1,5 triệu", 1_500_000),
        ("1.5tr", 1_500_000),
        ("1tr5", 1_500_000),
        ("1500k", 1_500_000),
        ("1.200.000đ", 1_200_000),
        ("dưới 1,5 triệu", 1_500_000),
        ("tầm 890k", 890_000),
        ("2 tỷ", 2_000_000_000),
    ],
)
def test_vn_money_parser(text: str, expected: int) -> None:
    assert parse_vnd_text(text) == expected
    assert parse_vnd_strict(text) == expected


def test_validate_vnd_rejects_float_negative_bool_overflow() -> None:
    with pytest.raises(ValueError):
        validate_vnd(1.5)
    with pytest.raises(ValueError):
        validate_vnd(-1)
    with pytest.raises(ValueError):
        validate_vnd(True)
    with pytest.raises(ValueError):
        validate_vnd(MAX_SAFE_VND + 1)


@given(st.integers(min_value=0, max_value=MAX_SAFE_VND))
def test_validate_vnd_hypothesis(amount: int) -> None:
    assert validate_vnd(amount) == amount


# --- A01: Telemetry ---


def test_telemetry_metrics_and_langsmith_opt_in() -> None:
    collector = TelemetryCollector()
    with collector.measure("shopping") as usage:
        usage["prompt_tokens"] = 10
        usage["completion_tokens"] = 20
    snap = collector.snapshot()
    assert snap["shopping"]["calls"] == 1
    assert snap["shopping"]["total_tokens"] == 30

    with langsmith_trace_context("test", inputs={"api_key": "sk-secret-1234567890"}) as bag:
        assert bag["enabled"] is False
        assert bag["inputs"]["api_key"] == REDACTED


# --- A02: LLM Adapters ---


@pytest.mark.asyncio
async def test_mock_llm_provider_offline_deterministic() -> None:
    provider = MockLLMProvider(embedding_dim=768)
    route = await provider.route_intent("Tìm mua bàn phím cơ dưới 1,5 triệu")
    assert route.intent == "shopping"
    assert route.budget_vnd == 1_500_000
    assert "shopping" in route.target_agents
    assert "sales" not in route.target_agents
    assert route.provider_mode == "mock"

    # Ambiguous demonstratives trigger clarification without injecting sales
    vague_buy = await provider.route_intent("Mua giúp tôi cái đó ngay đi.")
    assert vague_buy.requires_clarification is True
    assert vague_buy.intent == "clarify"
    assert vague_buy.target_agents == []

    vague_confirm = await provider.route_intent("Chốt giúp mình món kia nhé.")
    assert vague_confirm.requires_clarification is True
    assert vague_confirm.intent == "clarify"
    assert vague_confirm.target_agents == []

    # Sales/merchant reply & inventory queries route to sales
    sales_route = await provider.route_intent("Soạn phản hồi cho khách hàng và kiểm tra kho KB-MECH-01")
    assert sales_route.intent == "sales_quote"
    assert "sales" in sales_route.target_agents

    # Reminder about paying a bill routes to personal_task, not payment_checkout
    reminder_route = await provider.route_intent("Nhắc việc thanh toán hóa đơn điện ngày mai")
    assert reminder_route.intent == "personal_task"
    assert reminder_route.target_agents == ["personal"]

    emb = await provider.embed_texts(["bàn phím cơ", "bàn phím cơ"])
    assert emb.dimensions == 768
    assert len(emb.vectors[0]) == 768
    assert emb.vectors[0] == emb.vectors[1]
    norm = math.sqrt(sum(v * v for v in emb.vectors[0]))
    assert math.isclose(norm, 1.0, rel_tol=1e-6)

    verdict_ok = await provider.evaluate_grounding(
        question="Giá bàn phím?",
        draft_answer="Giá sản phẩm là 1.200.000 VND.",
        evidence_snippets=["KB-MECH-01 đơn giá 1200000 VND"],
    )
    assert verdict_ok.grounded is True
    assert verdict_ok.suggested_action == "pass"

    verdict_bad = await provider.evaluate_grounding(
        question="Giá bàn phím?",
        draft_answer="Giá chỉ 999.000 VND.",
        evidence_snippets=["KB-MECH-01 đơn giá 1200000 VND"],
    )
    assert verdict_bad.grounded is False
    assert verdict_bad.suggested_action == "repair"


@pytest.mark.asyncio
async def test_deepseek_adapter_strips_reasoning_content() -> None:
    class _FakeCompletions:
        async def create(self, **kwargs):  # type: ignore[no-untyped-def]
            # Ensure incoming reasoning_content was stripped
            assert all("reasoning_content" not in m for m in kwargs["messages"])
            msg = SimpleNamespace(
                content="Xin chào",
                reasoning_content="INTERNAL THOUGHT DO NOT LEAK",
                tool_calls=[],
            )
            return SimpleNamespace(
                model="deepseek-chat",
                choices=[SimpleNamespace(message=msg, finish_reason="stop")],
                usage=SimpleNamespace(prompt_tokens=12, completion_tokens=5),
            )

    fake_client = SimpleNamespace(chat=SimpleNamespace(completions=_FakeCompletions()))
    adapter = DeepSeekAdapter(Settings(_env_file=None), client=fake_client)
    res: TextGenerationResult = await adapter.generate(
        [{"role": "user", "content": "Hi", "reasoning_content": "should strip"}]
    )
    assert res.text == "Xin chào"
    assert res.provider_mode == "real"
    assert res.prompt_tokens == 12


@pytest.mark.asyncio
async def test_gemini_adapters_with_fake_client() -> None:
    class _FakeModels:
        async def generate_content(self, **kwargs):  # type: ignore[no-untyped-def]
            schema_name = kwargs["config"].response_schema.__name__
            if schema_name == "_GeminiRouteSchema":
                return SimpleNamespace(
                    parsed={
                        "intent": "shopping",
                        "target_agents": ["shopping", "sales"],
                        "requires_clarification": False,
                        "clarification_question_vi": None,
                        "budget_vnd": 1500000,
                        "confidence": 0.92,
                    }
                )
            return SimpleNamespace(
                parsed={
                    "grounded": True,
                    "unsupported_claims": [],
                    "suggested_action": "pass",
                    "reason_vi": "Hợp lệ",
                    "score": 0.98,
                }
            )

        async def embed_content(self, **kwargs):  # type: ignore[no-untyped-def]
            dim = kwargs["config"].output_dimensionality
            return SimpleNamespace(
                embeddings=[SimpleNamespace(values=[1.0] * dim) for _ in kwargs["contents"]]
            )

    fake_client = SimpleNamespace(aio=SimpleNamespace(models=_FakeModels()))
    cfg = Settings(EMBEDDING_DIM=768, _env_file=None)

    router = GeminiDecisionRouter(cfg, client=fake_client)
    route = await router.route_intent("Mua bàn phím")
    assert route.provider_mode == "real"
    assert route.budget_vnd == 1500000

    judge = GeminiJudgeAdapter(cfg, client=fake_client)
    verdict = await judge.evaluate_grounding(
        question="q", draft_answer="a", evidence_snippets=["e"]
    )
    assert verdict.grounded is True

    embedder = GeminiEmbeddingAdapter(cfg, client=fake_client, batch_size=2)
    emb = await embedder.embed_texts(["a", "b", "c"])
    assert len(emb.vectors) == 3
    assert len(emb.vectors[0]) == 768
    assert math.isclose(math.sqrt(sum(x * x for x in emb.vectors[0])), 1.0, rel_tol=1e-6)


@pytest.mark.asyncio
async def test_factory_degrades_cleanly_when_real_keys_missing() -> None:
    cfg = Settings(AI_PROVIDER_MODE="real", DEEPSEEK_API_KEY="", GEMINI_API_KEY="", _env_file=None)
    bundle = create_llm_bundle(cfg, allow_degraded_fallback=True)
    gen = await bundle.generator.generate([{"role": "user", "content": "Mua bàn phím"}])
    assert gen.provider_mode == "degraded"
    assert gen.degraded_reason is not None
    route = await bundle.router.route_intent("Kiểm tra ngân sách")
    assert route.provider_mode == "degraded"
    emb = await bundle.embedder.embed_texts(["hello"])
    assert emb.provider_mode == "degraded"
    assert len(emb.vectors[0]) == 768
    verdict = await bundle.judge.evaluate_grounding(
        question="q", draft_answer="1234", evidence_snippets=["1234"]
    )
    assert verdict.provider_mode == "degraded"
    assert deterministic_hash_embedding("abc", 768) == deterministic_hash_embedding("abc", 768)
