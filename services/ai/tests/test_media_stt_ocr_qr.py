"""Tests for media upload validation (T06), EXIF stripping, VN STT currency normalization, OCR mismatch, EMVCo VietQR TLV+CRC16, and 24h expiry -> 410 (T28)."""

from __future__ import annotations

import io
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.core.config import Settings
from app.media.ocr import InvoiceOCRService
from app.media.qr import VietQRParser, build_vietqr_payload, compute_emvco_crc16
from app.media.stt import VietnameseSTTService, normalize_vietnamese_spoken_text
from app.media.validators import validate_and_sanitize_image_upload, validate_audio_upload
from tests.conftest import (
    TENANT_A_PERSONAL_HEADERS,
    TENANT_B_PERSONAL_HEADERS,
    make_jpeg_with_exif,
    make_png_with_exif_and_text,
    make_wav_bytes,
)


def test_audio_wav_magic_bytes_and_duration_validation_t06() -> None:
    valid_wav = make_wav_bytes(duration_seconds=0.5, info_comment="Mua bàn phím dưới một triệu năm trăm nghìn đồng")
    validated = validate_audio_upload(valid_wav, declared_mime="audio/wav", filename="voice.wav")
    assert validated.mime_type == "audio/wav"
    assert validated.duration_seconds == pytest.approx(0.5, abs=0.05)

    # Reject disguised executable (MZ magic bytes)
    with pytest.raises(Exception) as exc_exe:
        validate_audio_upload(b"MZ\x90\x00" + b"\x00" * 64, declared_mime="audio/wav", filename="fake.wav")
    assert getattr(exc_exe.value, "code", None) == "UNSUPPORTED_MEDIA_TYPE"

    # Reject MIME mismatch (PNG disguised as audio/wav)
    png_bytes = make_png_with_exif_and_text()
    with pytest.raises(Exception) as exc_mime:
        validate_audio_upload(png_bytes, declared_mime="audio/wav", filename="not_audio.wav")
    assert getattr(exc_mime.value, "code", None) == "UNSUPPORTED_MEDIA_TYPE"

    # Reject >60s audio
    too_long_wav = make_wav_bytes(duration_seconds=2.0, sample_rate=8000)
    with pytest.raises(Exception) as exc_dur:
        validate_audio_upload(too_long_wav, declared_mime="audio/wav", max_audio_seconds=1)
    assert getattr(exc_dur.value, "code", None) == "AUDIO_TOO_LONG"


def test_qr_only_upload_skips_ocr_and_decodes_manual_payload(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def fail_if_called(*args: object, **kwargs: object) -> None:
        raise AssertionError("QR-only upload must not initialize OCR")

    monkeypatch.setattr(InvoiceOCRService, "extract_invoice_async", fail_if_called)
    payload = build_vietqr_payload(amount_vnd=999_000, order_ref="QR-ONLY-1")
    response = client.post(
        "/api/v1/media/image",
        headers=TENANT_A_PERSONAL_HEADERS,
        files={"file": ("qr-only.png", make_png_with_exif_and_text(), "image/png")},
        data={"qr_only": "true", "qr_payload_override": payload},
    )

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["vietqr"]["detected"] is True
    assert body["vietqr"]["amount_vnd"] == 999_000
    assert body["engine_mode"] == "unavailable"
    assert body["ocr"]["amount_vnd"] is None


def test_image_exif_stripping_removes_camera_and_gps_metadata() -> None:
    raw_jpeg = make_jpeg_with_exif()
    with Image.open(io.BytesIO(raw_jpeg)) as before:
        assert len(before.getexif()) >= 2

    sanitized = validate_and_sanitize_image_upload(
        raw_jpeg, declared_mime="image/jpeg", filename="receipt.jpg"
    )
    assert sanitized.mime_type == "image/jpeg"
    with Image.open(io.BytesIO(sanitized.cleaned_bytes)) as after:
        assert len(after.getexif()) == 0
    assert b"SecretCameraMake" not in sanitized.cleaned_bytes
    assert b"GPS-Tracker-Unit" not in sanitized.cleaned_bytes


@pytest.mark.asyncio
async def test_mock_ocr_never_calls_cloud_even_with_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = Settings(AI_PROVIDER_MODE="mock", GEMINI_API_KEY="synthetic-key", DEEPSEEK_API_KEY="synthetic-key", _env_file=None)
    service = InvoiceOCRService(settings)
    def blocked(*args, **kwargs):
        raise AssertionError("mock mode must not call cloud providers")
    async def blocked_async(*args, **kwargs):
        raise AssertionError("mock mode must not call cloud providers")
    monkeypatch.setattr(service, "_analyze_with_gemini_vision", blocked)
    monkeypatch.setattr(service, "_parse_with_deepseek", blocked)
    monkeypatch.setattr(service, "_parse_with_deepseek_async", blocked_async)
    monkeypatch.setattr(service, "_run_paddleocr", lambda _: [("Tổng cộng: 999.000 đ", 0.99)])
    image = make_png_with_exif_and_text()
    result = service.extract_invoice(image, mime_type="image/png")
    async_result = await service.extract_invoice_async(image, mime_type="image/png")
    assert result.amount_vnd == 999_000
    assert async_result.amount_vnd == 999_000
    assert result.engine_mode == async_result.engine_mode == "paddleocr"


@pytest.mark.asyncio
async def test_ocr_failure_is_not_reported_as_successful_analysis(monkeypatch: pytest.MonkeyPatch) -> None:
    service = InvoiceOCRService(Settings(AI_PROVIDER_MODE="mock", _env_file=None))
    monkeypatch.setattr(service, "_run_paddleocr", lambda _: None)
    image = make_png_with_exif_and_text()
    for result in [service.extract_invoice(image, mime_type="image/png"),
                   await service.extract_invoice_async(image, mime_type="image/png")]:
        assert result.engine_mode == "unavailable"
        assert result.requires_user_review is True
        assert result.amount_vnd is None
        assert "OCR_UNAVAILABLE" in result.mismatch_warnings


def test_vn_spoken_currency_normalization_and_stt_service() -> None:
    norm1, amt1 = normalize_vietnamese_spoken_text("Tìm bàn phím dưới một triệu năm trăm nghìn đồng")
    assert amt1 == 1_500_000
    assert "1.500.000 đồng" in norm1

    norm2, amt2 = normalize_vietnamese_spoken_text("Ngân sách một triệu hai trăm ba mươi nghìn đồng")
    assert amt2 == 1_230_000
    assert "1.230.000 đồng" in norm2

    stt = VietnameseSTTService()
    wav = make_wav_bytes(duration_seconds=0.4, info_comment="Mua bàn phím một triệu hai trăm ba mươi nghìn đồng")
    res = stt.transcribe_audio(wav, mime_type="audio/wav", duration_seconds=0.4)
    assert res.amount_vnd_hint == 1_230_000
    assert res.trust_class == "UNTRUSTED_USER_MEDIA"
    assert res.requires_user_review is True


@pytest.mark.media_cpu
def test_cpu_transcription_of_vietnamese_fixture() -> None:
    fixture = Path(__file__).parents[3] / "data" / "fixtures" / "media" / "vi_amount_1230000.wav"
    assert fixture.is_file(), "sourced Vietnamese audio fixture is required for CPU STT evidence"

    stt = VietnameseSTTService(
        Settings(_env_file=None, AI_PROVIDER_MODE="real", STT_MODEL="base")
    )
    assert stt.has_faster_whisper
    started = time.perf_counter()
    result = stt.transcribe_audio(
        fixture.read_bytes(), mime_type="audio/wav", filename=fixture.name
    )
    latency_ms = round((time.perf_counter() - started) * 1000, 1)
    print(f"CPU_STT engine={result.engine_mode} latency_ms={latency_ms} transcript={result.raw_transcript!r}")

    assert result.engine_mode == "faster-whisper", result.warnings
    assert result.amount_vnd_hint == 1_230_000
    assert result.requires_user_review is True
    assert result.trust_class == "UNTRUSTED_USER_MEDIA"


@pytest.mark.media_cpu
def test_cpu_ocr_vietnamese_receipt_requires_edit_on_mismatch() -> None:
    fixture = Path(__file__).parents[3] / "data" / "fixtures" / "media" / "vi_receipt_999000.png"
    assert fixture.is_file(), "synthetic Vietnamese receipt fixture is required for CPU OCR evidence"

    ocr = InvoiceOCRService(Settings(_env_file=None, AI_PROVIDER_MODE="real", OCR_LANG="vi"))
    assert ocr.has_paddleocr
    result = ocr.extract_invoice(
        fixture.read_bytes(),
        mime_type="image/png",
        filename=fixture.name,
        expected_amount_vnd=1_230_000,
        expected_merchant="TechShop VN",
    )

    assert result.engine_mode == "paddleocr"
    assert result.amount_vnd == 999_000
    assert result.merchant_name == "TechShop VN"
    assert result.invoice_date == "28/11/2026"
    assert any("AMOUNT_MISMATCH" in warning for warning in result.mismatch_warnings)
    assert result.requires_user_review is True
    assert all(field.provenance == "ocr:paddleocr" for field in result.fields)


def test_ocr_extraction_and_mismatch_warnings() -> None:
    ocr = InvoiceOCRService()
    res = ocr.extract_invoice(
        b"",
        mime_type="image/png",
        text_hint="Cửa hàng: TechVN Gear Shop\nMã đơn: ORD-1\nTổng cộng: 1.510.000 đ",
        expected_amount_vnd=1_230_000,
        expected_merchant="TechShop VN",
    )
    assert res.amount_vnd == 1_510_000
    assert res.trust_class == "UNTRUSTED_USER_MEDIA"
    assert any("AMOUNT_MISMATCH" in w for w in res.mismatch_warnings)
    assert any("MERCHANT_MISMATCH" in w for w in res.mismatch_warnings)


def test_emvco_vietqr_tlv_and_crc16_ccitt_false() -> None:
    payload = build_vietqr_payload(
        bank_bin="970436",
        account_no="1012345678",
        amount_vnd=1_230_000,
        order_ref="ORD-KB-01",
        merchant_name="TECHVN GEAR SHOP",
    )
    assert payload.endswith("6304" + compute_emvco_crc16(payload[:-4]))

    parser = VietQRParser()
    ok = parser.parse_emvco_payload(
        payload, expected_amount_vnd=1_230_000, expected_merchant="TECHVN GEAR SHOP"
    )
    assert ok.valid_tlv is True
    assert ok.crc_valid is True
    assert ok.is_vietqr_napas is True
    assert ok.is_vnd_currency is True
    assert ok.amount_vnd == 1_230_000
    assert ok.masked_beneficiary_account == "****5678"
    assert "1012345678" not in str(ok.raw_tags)
    assert ok.demo_label == "DEMO_VIETQR_PREVIEW"
    assert ok.warnings == []

    # Corrupt CRC -> flagged invalid
    tampered_crc = payload[:-1] + ("0" if payload[-1] != "0" else "1")
    bad_crc = parser.parse_emvco_payload(tampered_crc)
    assert bad_crc.crc_valid is False
    assert any("INVALID_CRC" in w for w in bad_crc.warnings)

    # Amount mismatch
    mismatch = parser.parse_emvco_payload(payload, expected_amount_vnd=915_000)
    assert any("AMOUNT_MISMATCH" in w for w in mismatch.warnings)


def test_media_endpoints_upload_acl_and_24h_expiry_returns_410_t28(client: TestClient) -> None:
    wav = make_wav_bytes(duration_seconds=0.3, info_comment="Mua bàn phím một triệu hai trăm ba mươi nghìn đồng")
    aud_resp = client.post(
        "/api/v1/media/audio",
        headers=TENANT_A_PERSONAL_HEADERS,
        files={"file": ("voice.wav", wav, "audio/wav")},
        data={"locale": "vi-VN", "consent_recorded": "true"},
    )
    assert aud_resp.status_code == 201, aud_resp.text
    aud_body = aud_resp.json()
    assert aud_body["trust_class"] == "UNTRUSTED_USER_MEDIA"
    assert aud_body["amount_vnd_hint"] == 1_230_000

    # Cross-tenant read denied
    cross_get = client.get(
        f"/api/v1/media/{aud_body['media_id']}",
        headers=TENANT_B_PERSONAL_HEADERS,
    )
    assert cross_get.status_code == 403

    # Upload QR image and test 24h expiry -> 410 Gone
    qr_payload = build_vietqr_payload(amount_vnd=1_230_000, order_ref="ORD-1", merchant_name="TECHSHOP")
    png_bytes = make_png_with_exif_and_text(
        text_hint="Cửa hàng: TECHSHOP\nTổng cộng: 1.510.000 đ",
        qr_hint=qr_payload,
    )
    img_resp = client.post(
        "/api/v1/media/image",
        headers=TENANT_A_PERSONAL_HEADERS,
        files={"file": ("receipt.png", png_bytes, "image/png")},
        data={"parse_qr": "true", "expected_amount_vnd": "1230000", "consent_recorded": "true"},
    )
    assert img_resp.status_code == 201, img_resp.text
    img_body = img_resp.json()
    assert any("AMOUNT_MISMATCH" in f for f in img_body["mismatch_flags"])
    assert img_body["vietqr"]["crc_valid"] is True

    # Simulate 24h+ expiration on stored asset -> GET /media/{id} must return 410
    repo = client.app.state.repo  # type: ignore[attr-defined]
    asset = repo._media_assets[img_body["media_id"]]
    repo._media_assets[img_body["media_id"]] = asset.model_copy(
        update={"expires_at": datetime.now(timezone.utc) - timedelta(minutes=1)}
    )
    expired_get = client.get(
        f"/api/v1/media/{img_body['media_id']}",
        headers=TENANT_A_PERSONAL_HEADERS,
    )
    assert expired_get.status_code == 410

    cleanup = client.post("/api/v1/media/cleanup-expired", headers=TENANT_A_PERSONAL_HEADERS)
    assert cleanup.status_code == 200
    assert cleanup.json()["purged_count"] >= 1
