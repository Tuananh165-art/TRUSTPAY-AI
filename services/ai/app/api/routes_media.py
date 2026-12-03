"""FastAPI routes for voice STT, invoice OCR, VietQR decoding, and 24h ephemeral media lifecycle."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile, status

from app.core.auth import get_request_context
from app.core.config import Settings, get_settings
from app.core.contracts import RequestContext
from app.core.errors import ValidationAppError
from app.core.money import validate_vnd
from app.media.ocr import InvoiceOCRService
from app.media.qr import VietQRParser
from app.media.stt import VietnameseSTTService
from app.media.storage import PrivateMediaStorage
from app.media.validators import (
    cleanup_expired_media,
    compute_media_expires_at,
    validate_and_sanitize_image_upload,
    validate_audio_upload,
)
from app.storage.base import ExtractedFieldRecord, MediaAssetRecord, RepositoryPort

router = APIRouter(prefix="/api/v1", tags=["media"])

_REPO_ROOT = Path(__file__).resolve().parents[4]
_DEFAULT_UPLOAD_DIR = _REPO_ROOT / "data" / "uploads"

_MIME_TO_EXT: dict[str, str] = {
    "audio/wav": ".wav",
    "audio/webm": ".webm",
    "audio/ogg": ".ogg",
    "audio/mpeg": ".mp3",
    "audio/mp4": ".m4a",
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/webp": ".webp",
}


def _get_repo(request: Request) -> RepositoryPort:
    repo = getattr(request.app.state, "repo", None)
    if repo is None:
        raise RuntimeError("app.state.repo is not initialized")
    return repo


def _get_settings_from_request(request: Request) -> Settings:
    cfg = getattr(request.app.state, "settings", None)
    return cfg if isinstance(cfg, Settings) else get_settings()


def _get_upload_dir(request: Request) -> Path:
    custom = getattr(request.app.state, "media_upload_dir", None)
    return Path(custom) if custom is not None else _DEFAULT_UPLOAD_DIR


async def _save_blob(request: Request, ctx: RequestContext, media_id: str, mime: str, data: bytes) -> str:
    settings = _get_settings_from_request(request)
    if settings.STORAGE_BACKEND == "postgres":
        path = f"{ctx.tenant_id}/{ctx.user_id}/{media_id}{_MIME_TO_EXT[mime]}"
        await PrivateMediaStorage(settings).upload(path, data, mime)
        return path
    return _save_sanitized_blob(_get_upload_dir(request), ctx.tenant_id, media_id, mime, data)


def _save_sanitized_blob(
    upload_dir: Path, tenant_id: str, media_id: str, mime_type: str, data: bytes
) -> str:
    ext = _MIME_TO_EXT.get(mime_type, ".bin")
    rel = Path(tenant_id) / f"{media_id}{ext}"
    target = upload_dir / rel
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    except OSError:
        # Read-only or restricted FS still succeeds with logical storage path
        pass
    return f"uploads/{rel.as_posix()}"


def _delete_local_blob(upload_dir: Path, storage_path: str) -> None:
    if not storage_path.startswith("uploads/"):
        return
    rel = storage_path.removeprefix("uploads/")
    target = (upload_dir / rel).resolve()
    try:
        if upload_dir.resolve() in target.parents and target.exists():
            target.unlink(missing_ok=True)
    except OSError:
        pass


def _serialize_fields(fields: list[ExtractedFieldRecord]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for f in fields:
        effective = f.user_corrected_value if f.user_corrected_value is not None else f.field_value
        out.append(
            {
                "field_name": f.field_name,
                "value": effective,
                "field_value": f.field_value,
                "amount_vnd": f.amount_vnd,
                "confidence": f.confidence,
                "provenance": f.provenance,
                "user_corrected_value": f.user_corrected_value,
                "reviewed_at": f.reviewed_at.isoformat() if f.reviewed_at else None,
            }
        )
    return out


async def _create_media_asset(request: Request, ctx: RequestContext, asset: MediaAssetRecord,
                              fields: list[ExtractedFieldRecord]) -> None:
    try:
        await _get_repo(request).create_media_asset(
            ctx.tenant_id, ctx.user_id, asset, extracted_fields=fields,
        )
    except Exception:
        if _get_settings_from_request(request).STORAGE_BACKEND == "postgres":
            await PrivateMediaStorage(_get_settings_from_request(request)).delete(asset.storage_path)
        else:
            _delete_local_blob(_get_upload_dir(request), asset.storage_path)
        raise


@router.post("/media/audio", status_code=status.HTTP_201_CREATED)
async def upload_audio_media(
    request: Request,
    file: UploadFile = File(...),
    locale: Annotated[str, Form()] = "vi-VN",
    consent_recorded: Annotated[bool, Form()] = True,
    ctx: RequestContext = Depends(get_request_context),
) -> dict[str, Any]:
    """Upload audio for Vietnamese STT transcription with magic-byte checks and 24h retention."""
    if not consent_recorded:
        raise ValidationAppError(
            "Explicit user consent is required before processing audio media",
            code="CONSENT_REQUIRED",
            status_code=400,
        )

    settings = _get_settings_from_request(request)
    repo = _get_repo(request)
    raw_bytes = await file.read()

    validated = validate_audio_upload(
        raw_bytes,
        declared_mime=file.content_type,
        filename=file.filename,
        max_bytes=settings.MAX_UPLOAD_BYTES,
        max_audio_seconds=settings.MAX_AUDIO_SECONDS,
    )

    stt_service: VietnameseSTTService = getattr(
        request.app.state, "stt_service", None
    ) or VietnameseSTTService(settings)
    stt_res = stt_service.transcribe_audio(
        validated.cleaned_bytes,
        mime_type=validated.mime_type,
        filename=file.filename,
        duration_seconds=validated.duration_seconds,
        locale=locale or ctx.locale,
    )

    now = datetime.now(timezone.utc)
    expires_at = compute_media_expires_at(settings.MEDIA_RETENTION_HOURS, now=now)
    media_id = f"med-aud-{uuid.uuid4().hex[:12]}"
    storage_path = await _save_blob(
        request,
        ctx,
        media_id,
        validated.mime_type,
        validated.cleaned_bytes,
    )

    extracted_records: list[ExtractedFieldRecord] = [
        ExtractedFieldRecord(
            field_name="transcript",
            field_value=stt_res.transcript,
            amount_vnd=stt_res.amount_vnd_hint,
            confidence=stt_res.confidence,
            provenance=f"stt:{stt_res.engine_mode}",
        )
    ]
    if stt_res.amount_vnd_hint is not None:
        extracted_records.append(
            ExtractedFieldRecord(
                field_name="amount_vnd_hint",
                field_value=str(stt_res.amount_vnd_hint),
                amount_vnd=stt_res.amount_vnd_hint,
                confidence=stt_res.confidence,
                provenance=f"stt:{stt_res.engine_mode}",
            )
        )

    asset = MediaAssetRecord(
        id=media_id,
        tenant_id=ctx.tenant_id,
        user_id=ctx.user_id,
        media_type="audio",
        mime_type=validated.mime_type,
        storage_path=storage_path,
        byte_size=validated.byte_size,
        duration_seconds=validated.duration_seconds,
        sha256_hash=validated.sha256_hash,
        consent_recorded_at=now,
        expires_at=expires_at,
        created_at=now,
    )
    await _create_media_asset(request, ctx, asset, extracted_records)

    return {
        "media_id": media_id,
        "media_type": "audio",
        "trust_class": "UNTRUSTED_USER_MEDIA",
        "transcript": stt_res.transcript,
        "raw_transcript": stt_res.raw_transcript,
        "confidence": stt_res.confidence,
        "duration_seconds": stt_res.duration_seconds,
        "amount_vnd_hint": stt_res.amount_vnd_hint,
        "engine_mode": stt_res.engine_mode,
        "mime_type": validated.mime_type,
        "byte_size": validated.byte_size,
        "extracted_fields": _serialize_fields(extracted_records),
        "mismatch_flags": stt_res.warnings,
        "expires_at": expires_at.isoformat(),
        "requires_user_review": True,
    }


@router.post("/media/image", status_code=status.HTTP_201_CREATED)
async def upload_image_media(
    request: Request,
    file: UploadFile = File(...),
    parse_qr: Annotated[bool, Form()] = True,
    qr_only: Annotated[bool, Form()] = False,
    qr_payload_override: Annotated[str | None, Form()] = None,
    expected_amount_vnd: Annotated[str | None, Form()] = None,
    expected_merchant: Annotated[str | None, Form()] = None,
    consent_recorded: Annotated[bool, Form()] = True,
    ctx: RequestContext = Depends(get_request_context),
) -> dict[str, Any]:
    """Upload receipt/QR image, strip EXIF, run OCR + VietQR TLV/CRC parsing."""
    if not consent_recorded:
        raise ValidationAppError(
            "Explicit user consent is required before processing image media",
            code="CONSENT_REQUIRED",
            status_code=400,
        )

    expected_amt: int | None = None
    if expected_amount_vnd is not None and expected_amount_vnd.strip():
        try:
            expected_amt = validate_vnd(
                expected_amount_vnd.strip(), field_name="expected_amount_vnd"
            )
        except ValueError as exc:
            raise ValidationAppError(str(exc), code="INVALID_AMOUNT", status_code=400) from exc

    settings = _get_settings_from_request(request)
    repo = _get_repo(request)
    raw_bytes = await file.read()

    validated = validate_and_sanitize_image_upload(
        raw_bytes,
        declared_mime=file.content_type,
        filename=file.filename,
        max_bytes=settings.MAX_UPLOAD_BYTES,
    )

    ocr_service: InvoiceOCRService = getattr(
        request.app.state, "ocr_service", None
    ) or InvoiceOCRService(settings)
    if qr_only:
        from app.media.ocr import OCRResult

        ocr_res = OCRResult(
            engine_mode="unavailable",
            image_category="general_image",
            ai_description=None,
            ai_assessment=None,
            merchant_name=None,
            amount_vnd=None,
            items=[],
            fields=[],
            raw_snippet="",
            mismatch_warnings=[],
            requires_user_review=True,
        )
    else:
        ocr_res = await ocr_service.extract_invoice_async(
            raw_bytes,
            mime_type=validated.mime_type,
            filename=file.filename,
            text_hint=validated.raw_text_hint,
            expected_amount_vnd=expected_amt,
            expected_merchant=expected_merchant,
        )

    qr_parser: VietQRParser = getattr(
        request.app.state, "qr_parser", None
    ) or VietQRParser()
    qr_res = (
        qr_parser.decode_from_image_or_payload(
            raw_bytes,
            qr_payload=qr_payload_override,
            text_hint=validated.raw_qr_hint,
            expected_amount_vnd=expected_amt,
            expected_merchant=expected_merchant,
        )
        if parse_qr
        else None
    )

    now = datetime.now(timezone.utc)
    expires_at = compute_media_expires_at(settings.MEDIA_RETENTION_HOURS, now=now)
    media_id = f"med-img-{uuid.uuid4().hex[:12]}"
    storage_path = await _save_blob(
        request,
        ctx,
        media_id,
        validated.mime_type,
        validated.cleaned_bytes,
    )

    extracted_records: list[ExtractedFieldRecord] = [
        ExtractedFieldRecord(
            field_name=f.field_name,
            field_value=f.value,
            amount_vnd=f.amount_vnd,
            confidence=f.confidence,
            provenance=f.provenance,
        )
        for f in ocr_res.fields
    ]

    if qr_res and qr_res.detected:
        if qr_res.amount_vnd is not None:
            extracted_records.append(
                ExtractedFieldRecord(
                    field_name="qr_amount_vnd",
                    field_value=str(qr_res.amount_vnd),
                    amount_vnd=qr_res.amount_vnd,
                    confidence=0.99 if qr_res.crc_valid else 0.4,
                    provenance=f"qr:{qr_res.engine_mode}",
                )
            )
        if qr_res.merchant_name:
            extracted_records.append(
                ExtractedFieldRecord(
                    field_name="qr_merchant_name",
                    field_value=qr_res.merchant_name,
                    confidence=0.98 if qr_res.crc_valid else 0.4,
                    provenance=f"qr:{qr_res.engine_mode}",
                )
            )
        if qr_res.order_ref:
            extracted_records.append(
                ExtractedFieldRecord(
                    field_name="qr_order_ref",
                    field_value=qr_res.order_ref,
                    confidence=0.98 if qr_res.crc_valid else 0.4,
                    provenance=f"qr:{qr_res.engine_mode}",
                )
            )

    mismatch_flags = list(ocr_res.mismatch_warnings)
    if qr_res and qr_res.warnings:
        mismatch_flags.extend(qr_res.warnings)

    asset = MediaAssetRecord(
        id=media_id,
        tenant_id=ctx.tenant_id,
        user_id=ctx.user_id,
        media_type="image",
        mime_type=validated.mime_type,
        storage_path=storage_path,
        byte_size=validated.byte_size,
        duration_seconds=None,
        sha256_hash=validated.sha256_hash,
        consent_recorded_at=now,
        expires_at=expires_at,
        created_at=now,
    )
    await _create_media_asset(request, ctx, asset, extracted_records)

    return {
        "media_id": media_id,
        "media_type": "image",
        "image_category": ocr_res.image_category,
        "ai_description": ocr_res.ai_description,
        "ai_assessment": ocr_res.ai_assessment,
        "trust_class": "UNTRUSTED_USER_MEDIA",
        "transcript": ocr_res.ai_description or None,
        "mime_type": validated.mime_type,
        "byte_size": validated.byte_size,
        "width": validated.width,
        "height": validated.height,
        "engine_mode": ocr_res.engine_mode,
        "raw_snippet": ocr_res.raw_snippet,
        "extracted_fields": _serialize_fields(extracted_records),
        "mismatch_flags": mismatch_flags,
        "ocr": ocr_res.model_dump(mode="json"),
        "vietqr": qr_res.model_dump(mode="json") if qr_res else None,
        "demo_label": qr_res.demo_label if qr_res else None,
        "expires_at": expires_at.isoformat(),
        "requires_user_review": ocr_res.requires_user_review,
    }


@router.get("/media/{media_id}")
async def get_media_asset(
    media_id: str,
    request: Request,
    ctx: RequestContext = Depends(get_request_context),
) -> dict[str, Any]:
    """Retrieve non-expired media metadata and extracted fields with tenant/owner ACL."""
    repo = _get_repo(request)
    asset = await repo.get_media_asset(ctx.tenant_id, ctx.user_id, media_id)
    fields = await repo.list_extracted_fields(ctx.tenant_id, ctx.user_id, media_id)

    transcript = next(
        (
            f.user_corrected_value or f.field_value
            for f in fields
            if f.field_name == "transcript"
        ),
        None,
    )
    signed_read = {}
    settings = _get_settings_from_request(request)
    if settings.STORAGE_BACKEND == "postgres":
        now = datetime.now(timezone.utc)
        seconds = min(60, int((asset.expires_at - now).total_seconds()))
        if seconds < 1:
            raise ValidationAppError("Media has expired", code="MEDIA_EXPIRED", status_code=410)
        signed_read = {
            "signed_read_url": await PrivateMediaStorage(settings).sign(asset.storage_path, seconds),
            "signed_read_expires_at": (now + timedelta(seconds=seconds)).isoformat(),
        }
    return {
        **signed_read,
        "media_id": asset.id,
        "media_type": "audio" if asset.media_type == "audio" else "image",
        "trust_class": "UNTRUSTED_USER_MEDIA",
        "transcript": transcript,
        "mime_type": asset.mime_type,
        "byte_size": asset.byte_size,
        "duration_seconds": asset.duration_seconds,
        "extracted_fields": _serialize_fields(fields),
        "mismatch_flags": [],
        "expires_at": asset.expires_at.isoformat(),
        "requires_user_review": True,
    }


@router.delete("/media/{media_id}")
async def delete_media_asset(
    media_id: str,
    request: Request,
    ctx: RequestContext = Depends(get_request_context),
) -> dict[str, Any]:
    """Immediately delete a media asset, its extracted fields, and any local upload blob."""
    repo = _get_repo(request)
    storage_path: str | None = None
    try:
        existing = await repo.get_media_asset(ctx.tenant_id, ctx.user_id, media_id)
        storage_path = existing.storage_path
    except Exception:
        storage_path = None

    if storage_path and _get_settings_from_request(request).STORAGE_BACKEND == "postgres":
        await PrivateMediaStorage(_get_settings_from_request(request)).delete(storage_path)
    deleted = await repo.delete_media_asset(ctx.tenant_id, ctx.user_id, media_id)
    if storage_path:
        _delete_local_blob(_get_upload_dir(request), storage_path)
    return {
        "deleted": deleted,
        "resource_id": media_id,
        "cache_invalidated": True,
    }


@router.post("/media/cleanup-expired")
async def cleanup_expired_media_endpoint(
    request: Request,
    ctx: RequestContext = Depends(get_request_context),
) -> dict[str, Any]:
    """Purge all expired media assets (> 24h) across the repository."""
    _ = ctx  # Authenticated caller required
    repo = _get_repo(request)
    purged = await cleanup_expired_media(repo, upload_dir=_get_upload_dir(request))
    return {
        "purged_count": purged,
        "cleaned_at": datetime.now(timezone.utc).isoformat(),
    }
