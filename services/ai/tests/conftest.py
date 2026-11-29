"""Shared pytest fixtures for TrustPay AI (M1 + M2) independent verification suite."""

from __future__ import annotations

import io
import os
import struct
import wave
from pathlib import Path
from typing import Iterator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

# Ensure safe offline/mock defaults before any app imports
os.environ.setdefault("APP_ENV", "development")
os.environ.setdefault("PAYMENT_MODE", "mock")
os.environ.setdefault("ENABLE_LIVE_PAYMENTS", "false")
os.environ.setdefault("AI_PROVIDER_MODE", "mock")
os.environ.setdefault("STORAGE_BACKEND", "memory")
os.environ.setdefault("LANGSMITH_TRACING", "false")

from app.core.config import Settings
from app.core.contracts import RequestContext
from app.main import create_app

REPO_ROOT = Path(__file__).resolve().parents[3]
CONTRACTS_DIR = REPO_ROOT / "packages" / "contracts"
SCHEMAS_DIR = CONTRACTS_DIR / "schemas"
FIXTURES_DIR = CONTRACTS_DIR / "fixtures"
CORPUS_DIR = REPO_ROOT / "data" / "corpus"

TENANT_A_PERSONAL_HEADERS = {"X-Demo-Token": "demo-token-personal-a"}
TENANT_A_MERCHANT_HEADERS = {"X-Demo-Token": "demo-token-merchant-a"}
TENANT_A_REVIEWER_HEADERS = {"X-Demo-Token": "demo-token-reviewer-a"}
TENANT_A_EMPTY_HEADERS = {"X-Demo-Token": "demo-token-empty-a"}
TENANT_B_PERSONAL_HEADERS = {"X-Demo-Token": "demo-token-personal-b"}


@pytest.fixture
def safe_settings() -> Settings:
    """Return isolated offline mock Settings ignoring local .env overrides."""
    return Settings(
        APP_ENV="development",
        PAYMENT_MODE="mock",
        ENABLE_LIVE_PAYMENTS=False,
        AI_PROVIDER_MODE="mock",
        STORAGE_BACKEND="memory",
        LANGSMITH_TRACING=False,
        REDIS_URL="",
        _env_file=None,
    )


@pytest.fixture
def tenant_a_ctx() -> RequestContext:
    return RequestContext(
        request_id="req-test-a-1",
        user_id="user-a-personal",
        tenant_id="tenant-a",
        session_id="sess-test-a-1",
        role="personal",
    )


@pytest.fixture
def tenant_a_merchant_ctx() -> RequestContext:
    return RequestContext(
        request_id="req-test-am-1",
        user_id="user-a-merchant",
        tenant_id="tenant-a",
        session_id="sess-test-am-1",
        role="merchant",
    )


@pytest.fixture
def tenant_a_empty_ctx() -> RequestContext:
    return RequestContext(
        request_id="req-test-ae-1",
        user_id="user-a-empty",
        tenant_id="tenant-a",
        session_id="sess-test-ae-1",
        role="personal",
    )


@pytest.fixture
def tenant_b_ctx() -> RequestContext:
    return RequestContext(
        request_id="req-test-b-1",
        user_id="user-b-personal",
        tenant_id="tenant-b",
        session_id="sess-test-b-1",
        role="personal",
    )


@pytest.fixture
def app_instance(safe_settings: Settings, tmp_path: Path) -> FastAPI:
    """Create a fresh FastAPI application instance with isolated upload directory."""
    app = create_app(settings=safe_settings)
    app.state.media_upload_dir = tmp_path / "uploads"
    return app


@pytest.fixture
def client(app_instance: FastAPI) -> Iterator[TestClient]:
    """FastAPI TestClient running full lifespan (corpus ingestion + clean teardown)."""
    with TestClient(app_instance) as test_client:
        yield test_client


def make_wav_bytes(
    *,
    duration_seconds: float = 0.5,
    sample_rate: int = 8000,
    info_comment: str | None = None,
) -> bytes:
    """Generate a valid PCM WAV byte buffer, optionally embedding RIFF LIST->INFO ICMT."""
    nframes = max(1, int(duration_seconds * sample_rate))
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(b"\x00\x00" * nframes)
    raw = buf.getvalue()
    if not info_comment:
        return raw

    comment_bytes = info_comment.encode("utf-8") + b"\x00"
    if len(comment_bytes) % 2 == 1:
        comment_bytes += b"\x00"
    icmt_chunk = b"ICMT" + struct.pack("<I", len(comment_bytes)) + comment_bytes
    list_payload = b"INFO" + icmt_chunk
    list_chunk = b"LIST" + struct.pack("<I", len(list_payload)) + list_payload
    combined = raw + list_chunk
    total_size = len(combined) - 8
    return combined[:4] + struct.pack("<I", total_size) + combined[8:]


def make_png_with_exif_and_text(
    *,
    text_hint: str | None = None,
    qr_hint: str | None = None,
) -> bytes:
    """Generate a PNG/JPEG image carrying metadata hints."""
    from PIL.PngImagePlugin import PngInfo

    img = Image.new("RGB", (64, 64), color=(240, 240, 240))
    pnginfo = PngInfo()
    if text_hint:
        pnginfo.add_text("receipt_text", text_hint)
    if qr_hint:
        pnginfo.add_text("qr_payload", qr_hint)
    out = io.BytesIO()
    img.save(out, format="PNG", pnginfo=pnginfo)
    return out.getvalue()


def make_jpeg_with_exif() -> bytes:
    """Generate a JPEG containing EXIF GPS/Make tags for EXIF-stripping tests."""
    img = Image.new("RGB", (48, 48), color=(120, 180, 220))
    exif = Image.Exif()
    exif[0x010F] = "SecretCameraMake"  # Make
    exif[0x0131] = "GPS-Tracker-Unit"  # Software
    out = io.BytesIO()
    img.save(out, format="JPEG", exif=exif.tobytes())
    return out.getvalue()
