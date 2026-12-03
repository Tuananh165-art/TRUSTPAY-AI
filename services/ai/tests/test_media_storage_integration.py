"""Local Supabase Storage lifecycle checks; requires a disposable local stack."""

from __future__ import annotations

import base64
import asyncio
import hashlib
import hmac
import json
import os
import secrets
import time
import uuid
from datetime import datetime, timezone

import httpx
import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.conninfo import make_conninfo
from psycopg.sql import Literal, SQL

from app.core.config import Settings
from app.main import create_app
from tests.conftest import make_wav_bytes

pytestmark = pytest.mark.integration


def _jwt(secret: str, claims: dict[str, object]) -> str:
    encode = lambda value: base64.urlsafe_b64encode(
        json.dumps(value, separators=(",", ":")).encode()
    ).rstrip(b"=").decode()
    header = encode({"alg": "HS256", "typ": "JWT"})
    payload = encode(claims)
    body = f"{header}.{payload}"
    signature = base64.urlsafe_b64encode(
        hmac.new(secret.encode(), body.encode(), hashlib.sha256).digest()
    ).rstrip(b"=").decode()
    return f"{body}.{signature}"


def test_private_media_expires_and_is_deleted(monkeypatch: pytest.MonkeyPatch) -> None:
    admin_dsn = os.getenv("TRUSTPAY_TEST_ADMIN_DSN")
    supabase_url = os.getenv("SUPABASE_URL")
    service_key = os.getenv("SUPABASE_SERVICE_ROLE_KEY")
    jwt_secret = os.getenv("SUPABASE_JWT_SECRET")
    if not all((admin_dsn, supabase_url, service_key, jwt_secret)):
        pytest.skip("local Supabase database and Storage credentials are required")
    admin_dsn = make_conninfo(admin_dsn, connect_timeout=5)

    suffix = uuid.uuid4().hex[:12]
    tenant_id, user_id = f"tp-media-{suffix}", f"tp-user-{suffix}"
    password = secrets.token_urlsafe(32)
    with psycopg.connect(admin_dsn, autocommit=True) as admin:
        admin.execute(
            "INSERT INTO public.tenants (id, slug, name) VALUES (%s, %s, %s)",
            (tenant_id, tenant_id, "Synthetic media tenant"),
        )
        admin.execute(
            "INSERT INTO public.profiles (id, display_name) VALUES (%s, %s)",
            (user_id, "Synthetic media user"),
        )
        admin.execute(
            "INSERT INTO public.memberships (tenant_id, user_id, role, status) "
            "VALUES (%s, %s, 'personal', 'active')",
            (tenant_id, user_id),
        )
        admin.execute(SQL("ALTER ROLE trustpay_runtime PASSWORD {}").format(Literal(password)))

    runtime_dsn = make_conninfo(admin_dsn, user="trustpay_runtime", password=password)
    settings = Settings(
        APP_ENV="test",
        STORAGE_BACKEND="postgres",
        DATABASE_URL=runtime_dsn,
        SUPABASE_URL=supabase_url,
        SUPABASE_SERVICE_ROLE_KEY=service_key,
        SUPABASE_JWT_SECRET=jwt_secret,
        REDIS_URL="",
        AI_PROVIDER_MODE="mock",
        _env_file=None,
    )
    user_token = _jwt(jwt_secret, {
        "sub": user_id,
        "tenant_id": tenant_id,
        "app_metadata": {"tenant_id": tenant_id},
        "role": "authenticated",
        "iat": int(datetime.now(timezone.utc).timestamp()),
        "exp": int(datetime.now(timezone.utc).timestamp()) + 300,
    })
    user_headers = {"Authorization": f"Bearer {user_token}"}
    object_key: str | None = None
    media_id: str | None = None
    try:
        if os.name == "nt":
            asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
        app = create_app(settings)
        with TestClient(app) as client:
            invalid_magic = client.post("/api/v1/media/audio", headers=user_headers,
                files={"file": ("fake.wav", b"MZ" + bytes(64), "audio/wav")})
            assert invalid_magic.status_code == 400
            with monkeypatch.context() as patcher:
                patcher.setattr(settings, "MAX_UPLOAD_BYTES", 10)
                too_large = client.post("/api/v1/media/audio", headers=user_headers,
                    files={"file": ("voice.wav", make_wav_bytes(), "audio/wav")})
                assert too_large.status_code == 413
            with monkeypatch.context() as patcher:
                patcher.setattr(settings, "MAX_AUDIO_SECONDS", 1)
                too_long = client.post("/api/v1/media/audio", headers=user_headers,
                    files={"file": ("voice.wav", make_wav_bytes(duration_seconds=2), "audio/wav")})
                assert too_long.status_code == 400
            upload = client.post(
                "/api/v1/media/audio",
                headers=user_headers,
                files={"file": ("voice.wav", make_wav_bytes(duration_seconds=0.2), "audio/wav")},
                data={"consent_recorded": "true"},
            )
            assert upload.status_code == 201, upload.text
            media_id = upload.json()["media_id"]
            with psycopg.connect(admin_dsn) as admin:
                row = admin.execute(
                    "SELECT storage_path FROM public.media_assets WHERE id = %s",
                    (media_id,),
                ).fetchone()
            assert row is not None
            object_key = row[0]
            assert object_key.startswith(f"{tenant_id}/{user_id}/")

            metadata = client.get(f"/api/v1/media/{media_id}", headers=user_headers)
            assert metadata.status_code == 200, metadata.text
            signed_url = metadata.json()["signed_read_url"]
            expiry = datetime.fromisoformat(metadata.json()["signed_read_expires_at"])
            assert 0 < (expiry - datetime.now(timezone.utc)).total_seconds() <= 60
            signed_read = httpx.get(supabase_url.rstrip("/") + signed_url, timeout=10)
            assert signed_read.status_code == 200
            assert signed_read.content == make_wav_bytes(duration_seconds=0.2)

            direct_url = f"{supabase_url.rstrip('/')}/storage/v1/object/authenticated/trustpay-private-media/{object_key}"
            owner_read = httpx.get(direct_url, headers={"apikey": service_key, **user_headers}, timeout=10)
            assert owner_read.status_code == 200, owner_read.text

            other_user = _jwt(jwt_secret, {
                "sub": f"tp-other-{suffix}",
                "tenant_id": tenant_id,
                "app_metadata": {"tenant_id": tenant_id},
                "role": "authenticated",
                "iat": int(datetime.now(timezone.utc).timestamp()),
                "exp": int(datetime.now(timezone.utc).timestamp()) + 300,
            })
            direct_read = httpx.get(
                f"{supabase_url.rstrip('/')}/storage/v1/object/authenticated/trustpay-private-media/{object_key}",
                headers={"apikey": service_key, "Authorization": f"Bearer {other_user}"},
                timeout=10,
            )
            assert direct_read.status_code in {400, 403, 404}

            other_tenant = _jwt(jwt_secret, {
                "sub": user_id, "tenant_id": "other-tenant",
                "app_metadata": {"tenant_id": "other-tenant"},
                "role": "authenticated",
                "exp": int(datetime.now(timezone.utc).timestamp()) + 300,
            })
            cross_tenant = httpx.get(direct_url, headers={
                "apikey": service_key, "Authorization": f"Bearer {other_tenant}",
            }, timeout=10)
            assert cross_tenant.status_code in {400, 403, 404}

            async def fail_metadata(*args, **kwargs):
                raise RuntimeError("synthetic metadata write failure")

            with monkeypatch.context() as patcher:
                patcher.setattr(app.state.repo, "create_media_asset", fail_metadata)
                with pytest.raises(RuntimeError, match="synthetic metadata write failure"):
                    client.post("/api/v1/media/audio", headers=user_headers,
                        files={"file": ("voice.wav", make_wav_bytes(duration_seconds=0.2), "audio/wav")})
            with psycopg.connect(admin_dsn) as admin:
                object_count = admin.execute(
                    "SELECT count(*) FROM storage.objects WHERE bucket_id = 'trustpay-private-media' AND name LIKE %s",
                    (f"{tenant_id}/{user_id}/%",),
                ).fetchone()[0]
            assert object_count == 1, "failed metadata must not leave an orphaned blob"

            disposable = client.post("/api/v1/media/audio", headers=user_headers,
                files={"file": ("delete.wav", make_wav_bytes(duration_seconds=0.2), "audio/wav")})
            assert disposable.status_code == 201
            disposable_id = disposable.json()["media_id"]
            deleted = client.delete(f"/api/v1/media/{disposable_id}", headers=user_headers)
            assert deleted.status_code == 200
            with psycopg.connect(admin_dsn) as admin:
                remaining = admin.execute(
                    "SELECT count(*) FROM storage.objects WHERE bucket_id = 'trustpay-private-media' AND name LIKE %s",
                    (f"{tenant_id}/{user_id}/%",),
                ).fetchone()[0]
            assert remaining == 1

            # More than one database page must be drained in the same cleanup pass.
            with psycopg.connect(admin_dsn, autocommit=True) as admin:
                admin.execute(
                    "INSERT INTO public.media_assets "
                    "(id, tenant_id, user_id, media_type, mime_type, storage_path, byte_size, "
                    "sha256_hash, consent_recorded_at, expires_at) "
                    "SELECT 'batch-' || %s || '-' || n, %s, %s, 'audio', 'audio/wav', "
                    "'batch/' || %s || '/' || n, 1, repeat('a',64), NOW(), NOW() + interval '20 seconds' "
                    "FROM generate_series(1,101) n",
                    (suffix, tenant_id, user_id, suffix),
                )
            removed = []
            async def remove_batch(path):
                removed.append(path)
            with monkeypatch.context() as patcher:
                patcher.setattr(app.state.repo.media_storage, "delete", remove_batch)
                count = client.portal.call(app.state.repo.purge_expired_media)
            assert count >= 101
            assert len([path for path in removed if path.startswith(f"batch/{suffix}/")]) == 101

            automatic = client.post("/api/v1/media/audio", headers=user_headers,
                files={"file": ("automatic.wav", make_wav_bytes(duration_seconds=0.2), "audio/wav")})
            assert automatic.status_code == 201
            automatic_id = automatic.json()["media_id"]
            with psycopg.connect(admin_dsn, autocommit=True) as admin:
                path, deadline = admin.execute(
                    "UPDATE public.media_assets SET expires_at = NOW() + INTERVAL '45 seconds' "
                    "WHERE id = %s RETURNING storage_path, expires_at", (automatic_id,)
                ).fetchone()
                started = time.monotonic()
                while True:
                    present = admin.execute(
                        "SELECT EXISTS (SELECT 1 FROM storage.objects WHERE bucket_id = "
                        "'trustpay-private-media' AND name = %s)", (path,),
                    ).fetchone()[0]
                    if not present:
                        break
                    assert datetime.now(timezone.utc) < deadline, "worker missed deletion deadline"
                    time.sleep(0.5)
                assert datetime.now(timezone.utc) < deadline
                print(f"automatic_physical_delete_seconds={time.monotonic() - started:.2f}")

            with psycopg.connect(admin_dsn, autocommit=True) as admin:
                admin.execute(
                    "UPDATE public.media_assets SET expires_at = NOW() - INTERVAL '1 second' WHERE id = %s",
                    (media_id,),
                )
            expired = client.get(f"/api/v1/media/{media_id}", headers=user_headers)
            assert expired.status_code in {404, 410}, expired.text
            expired_direct = httpx.get(direct_url, headers={"apikey": service_key, **user_headers}, timeout=10)
            assert expired_direct.status_code in {400, 403, 404}
            async def unavailable_storage(path):
                raise RuntimeError("synthetic storage outage")

            with monkeypatch.context() as patcher:
                patcher.setattr(app.state.repo.media_storage, "delete", unavailable_storage)
                with pytest.raises(RuntimeError, match="synthetic storage outage"):
                    client.post("/api/v1/media/cleanup-expired", headers=user_headers)
            with psycopg.connect(admin_dsn) as admin:
                pending = admin.execute(
                    "SELECT blob_deleted_at FROM public.media_assets WHERE id = %s", (media_id,)
                ).fetchone()
                assert pending == (None,)
            with psycopg.connect(admin_dsn, autocommit=True) as admin:
                admin.execute(
                    "UPDATE public.media_assets SET expires_at = NOW() + INTERVAL '20 seconds' WHERE id = %s",
                    (media_id,),
                )

        # Restart must delete near-expiry objects before TTL without a user cleanup request.
        with TestClient(create_app(settings)) as restarted:
            expired = restarted.get(f"/api/v1/media/{media_id}", headers=user_headers)
            assert expired.status_code in {404, 410}

        with psycopg.connect(admin_dsn) as admin:
            stored = admin.execute(
                "SELECT count(*) FROM storage.objects WHERE bucket_id = 'trustpay-private-media' AND name = %s",
                (object_key,),
            ).fetchone()[0]
        assert stored == 0
        after_cleanup = httpx.get(supabase_url.rstrip("/") + signed_url, timeout=10)
        assert after_cleanup.status_code in {400, 404, 410}
    finally:
        if object_key and supabase_url and service_key:
            httpx.request(
                "DELETE",
                f"{supabase_url.rstrip('/')}/storage/v1/object/trustpay-private-media",
                headers={"apikey": service_key, "Authorization": f"Bearer {service_key}"},
                json={"prefixes": [object_key]},
                timeout=10,
            )
        with psycopg.connect(admin_dsn, autocommit=True) as admin:
            admin.execute(
                "DELETE FROM public.tenants WHERE id = %s", (tenant_id,)
            )
            admin.execute(
                "DELETE FROM public.profiles WHERE id = %s", (user_id,)
            )
            admin.execute("ALTER ROLE trustpay_runtime PASSWORD NULL")
