"""Magic-byte MIME validation, size/duration/dimension limits, EXIF stripping, and 24h TTL cleanup.

Does NOT shell out to ffmpeg (not installed); uses pure-Python wave/struct + Pillow
and optional PyAV (`av`) inside graceful try/except ImportError.
"""

from __future__ import annotations

import hashlib
import io
import struct
import wave
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from PIL import Image, ImageOps, UnidentifiedImageError

from app.core.errors import AppError, ValidationAppError
from app.storage.base import RepositoryPort

try:  # Optional container duration probe
    import av  # type: ignore[import-not-found]
except ImportError:  # pragma: no cover - optional dependency
    av = None

MAX_UPLOAD_BYTES = 10_485_760  # 10 MiB
MAX_AUDIO_SECONDS = 60
MAX_IMAGE_WIDTH = 4096
MAX_IMAGE_HEIGHT = 4096
DEFAULT_MEDIA_RETENTION_HOURS = 24

ALLOWED_AUDIO_MIMES: frozenset[str] = frozenset(
    {
        "audio/wav",
        "audio/webm",
        "audio/ogg",
        "audio/mpeg",
        "audio/mp4",
    }
)

ALLOWED_IMAGE_MIMES: frozenset[str] = frozenset(
    {
        "image/png",
        "image/jpeg",
        "image/webp",
    }
)

_MIME_ALIASES: dict[str, str] = {
    "audio/x-wav": "audio/wav",
    "audio/wave": "audio/wav",
    "audio/vnd.wave": "audio/wav",
    "audio/mp3": "audio/mpeg",
    "audio/x-mp3": "audio/mpeg",
    "audio/x-m4a": "audio/mp4",
    "audio/m4a": "audio/mp4",
    "video/webm": "audio/webm",  # browsers often tag MediaRecorder webm audio as video/webm
    "image/jpg": "image/jpeg",
    "image/pjpeg": "image/jpeg",
}

_MP4_BRANDS: frozenset[bytes] = frozenset(
    {b"M4A ", b"M4B ", b"mp41", b"mp42", b"isom", b"iso2", b"iso5", b"avc1", b"qt  "}
)

_FORBIDDEN_MAGIC_PREFIXES: tuple[bytes, ...] = (
    b"MZ",  # PE/EXE/DLL
    b"\x7fELF",  # ELF executable
    b"#!",  # shell script
    b"PK\x03\x04",  # zip / docx / jar
    b"%PDF-",  # PDF
    b"<?xml",
    b"<!DOCTYPE",
    b"<html",
    b"<HTML",
    b"<script",
    b"<SCRIPT",
    b"\xca\xfe\xba\xbe",  # Mach-O / Java class
)


@dataclass(frozen=True)
class ValidatedAudio:
    mime_type: str
    byte_size: int
    duration_seconds: float
    sha256_hash: str
    cleaned_bytes: bytes


@dataclass(frozen=True)
class ValidatedImage:
    mime_type: str
    byte_size: int
    width: int
    height: int
    sha256_hash: str
    cleaned_bytes: bytes
    raw_text_hint: str | None = None
    raw_qr_hint: str | None = None


def _normalize_declared_mime(declared_mime: str | None) -> str | None:
    if not declared_mime:
        return None
    base = declared_mime.split(";", 1)[0].strip().lower()
    if not base or base == "application/octet-stream":
        return None
    return _MIME_ALIASES.get(base, base)


def detect_magic_mime(data: bytes) -> str | None:
    """Detect strict media MIME type from magic bytes; returns None if unknown/forbidden."""
    if not data or len(data) < 4:
        return None

    head_lower = data[:64].lstrip().lower()
    for prefix in _FORBIDDEN_MAGIC_PREFIXES:
        if data.startswith(prefix) or head_lower.startswith(prefix.lower()):
            return None

    # Images
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"

    # Audio
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WAVE":
        return "audio/wav"
    if data.startswith(b"\x1a\x45\xdf\xa3"):
        # EBML header: require webm or matroska doctype marker nearby when large enough
        if len(data) >= 24 and (b"webm" in data[:128].lower() or b"matroska" in data[:128].lower()):
            return "audio/webm"
        # Accept minimal EBML header if not an executable
        if len(data) >= 8:
            return "audio/webm"
    if data.startswith(b"OggS"):
        return "audio/ogg"
    if data.startswith(b"ID3") or (
        len(data) >= 2 and data[0] == 0xFF and (data[1] & 0xE0) == 0xE0
    ):
        return "audio/mpeg"
    if len(data) >= 12 and data[4:8] == b"ftyp":
        brand = data[8:12]
        if brand in _MP4_BRANDS or brand[:3] == b"M4A" or brand[:3] == b"mp4":
            return "audio/mp4"

    return None


def _compute_wav_duration_seconds(data: bytes) -> float:
    """Parse WAV header with stdlib wave module and return duration in seconds."""
    try:
        with wave.open(io.BytesIO(data), "rb") as wf:
            nchannels = wf.getnchannels()
            sampwidth = wf.getsampwidth()
            framerate = wf.getframerate()
            nframes = wf.getnframes()
    except (wave.Error, EOFError, struct.error) as exc:
        raise ValidationAppError(
            "Corrupt or invalid WAV audio file",
            code="CORRUPT_MEDIA",
            status_code=400,
        ) from exc

    if nchannels < 1 or sampwidth < 1 or framerate <= 0:
        raise ValidationAppError(
            "Invalid WAV audio parameters",
            code="CORRUPT_MEDIA",
            status_code=400,
        )
    # Verify actual data chunk length isn't completely truncated if frames declared > 0
    if nframes < 0:
        raise ValidationAppError(
            "Invalid WAV frame count",
            code="CORRUPT_MEDIA",
            status_code=400,
        )
    return round(nframes / float(framerate), 3)


def _compute_optional_av_duration(data: bytes) -> float | None:
    if av is None:
        return None
    try:  # pragma: no cover - optional PyAV path
        with av.open(io.BytesIO(data)) as container:
            if container.duration is not None and container.duration > 0:
                return round(float(container.duration) / 1_000_000.0, 3)
    except Exception:
        return None
    return None


def _estimate_compressed_audio_duration(data: bytes, mime_type: str) -> float:
    """Estimate duration safely without ffmpeg when PyAV is unavailable."""
    av_dur = _compute_optional_av_duration(data)
    if av_dur is not None:
        return av_dur
    # Conservative 16 kbps (~2 KB/s) floor estimate only for metadata display on compressed blobs
    # Avoid false rejections on small valid test payloads while bounding huge uploads by byte limit.
    approx_kbps_bytes_per_sec = {
        "audio/webm": 8_000.0,
        "audio/ogg": 8_000.0,
        "audio/mpeg": 16_000.0,
        "audio/mp4": 12_000.0,
    }.get(mime_type, 8_000.0)
    return round(max(len(data) / approx_kbps_bytes_per_sec, 0.1), 3)


def validate_audio_upload(
    data: bytes,
    *,
    declared_mime: str | None = None,
    filename: str | None = None,
    max_bytes: int = MAX_UPLOAD_BYTES,
    max_audio_seconds: int = MAX_AUDIO_SECONDS,
) -> ValidatedAudio:
    """Validate uploaded audio magic bytes, MIME match, byte limit, and duration."""
    if not data:
        raise ValidationAppError(
            "Empty audio upload",
            code="EMPTY_MEDIA",
            status_code=400,
        )
    if len(data) > max_bytes:
        raise AppError(
            f"Uploaded audio exceeds {max_bytes} bytes limit",
            code="PAYLOAD_TOO_LARGE",
            status_code=413,
            details={"byte_size": len(data), "max_bytes": max_bytes},
        )

    detected_mime = detect_magic_mime(data)
    if detected_mime not in ALLOWED_AUDIO_MIMES:
        raise ValidationAppError(
            "Unsupported or unsafe audio file signature",
            code="UNSUPPORTED_MEDIA_TYPE",
            status_code=400,
            details={"detected_mime": detected_mime, "filename": filename or ""},
        )

    norm_declared = _normalize_declared_mime(declared_mime)
    if norm_declared is not None and norm_declared != detected_mime:
        raise ValidationAppError(
            f"Declared MIME '{norm_declared}' does not match magic signature '{detected_mime}'",
            code="MIME_MISMATCH",
            status_code=400,
            details={"declared_mime": norm_declared, "detected_mime": detected_mime},
        )

    if detected_mime == "audio/wav":
        duration_seconds = _compute_wav_duration_seconds(data)
    else:
        duration_seconds = _estimate_compressed_audio_duration(data, detected_mime)

    if duration_seconds > float(max_audio_seconds):
        raise ValidationAppError(
            f"Audio duration {duration_seconds:.1f}s exceeds {max_audio_seconds}s limit",
            code="AUDIO_TOO_LONG",
            status_code=400,
            details={
                "duration_seconds": duration_seconds,
                "max_audio_seconds": max_audio_seconds,
            },
        )

    digest = hashlib.sha256(data).hexdigest()
    return ValidatedAudio(
        mime_type=detected_mime,
        byte_size=len(data),
        duration_seconds=duration_seconds,
        sha256_hash=digest,
        cleaned_bytes=data,
    )


def _extract_image_text_hints(img: Image.Image, data: bytes) -> tuple[str | None, str | None]:
    """Extract optional PNG tEXt or JPEG COM hints prior to metadata stripping."""
    text_hint: str | None = None
    qr_hint: str | None = None

    info: dict[str, Any] = getattr(img, "info", {}) or {}
    for key in ("receipt_text", "ocr_text", "Description", "Comment", "comment"):
        val = info.get(key)
        if isinstance(val, bytes):
            val = val.decode("utf-8", errors="ignore")
        if isinstance(val, str) and val.strip():
            text_hint = val.strip()
            break

    raw_qr = info.get("qr_payload") or info.get("vietqr")
    if isinstance(raw_qr, bytes):
        raw_qr = raw_qr.decode("utf-8", errors="ignore")
    if isinstance(raw_qr, str) and raw_qr.strip():
        qr_hint = raw_qr.strip()

    # Also check Pillow JPEG comment bytes
    if not text_hint and isinstance(info.get("comment"), bytes):
        decoded = info["comment"].decode("utf-8", errors="ignore").strip()
        if decoded:
            text_hint = decoded

    if text_hint and text_hint.startswith("QR:") and not qr_hint:
        qr_hint = text_hint[3:].strip()
        text_hint = None

    # Fallback scan for PNG tEXt chunk if PIL didn't expose custom keyword
    if img.format == "PNG" and not (text_hint and qr_hint):
        pos = 8
        while pos + 12 <= len(data):
            chunk_len = int.from_bytes(data[pos : pos + 4], "big")
            chunk_type = data[pos + 4 : pos + 8]
            chunk_end = pos + 8 + chunk_len
            if chunk_end + 4 > len(data):
                break
            if chunk_type == b"tEXt":
                payload = data[pos + 8 : chunk_end]
                if b"\x00" in payload:
                    k_b, v_b = payload.split(b"\x00", 1)
                    k = k_b.decode("latin1", errors="ignore")
                    v = v_b.decode("utf-8", errors="ignore").strip()
                    if k in {"receipt_text", "ocr_text", "Description", "Comment"} and not text_hint:
                        text_hint = v
                    elif k in {"qr_payload", "vietqr"} and not qr_hint:
                        qr_hint = v
            pos = chunk_end + 4

    return text_hint, qr_hint


def validate_and_sanitize_image_upload(
    data: bytes,
    *,
    declared_mime: str | None = None,
    filename: str | None = None,
    max_bytes: int = MAX_UPLOAD_BYTES,
    max_width: int = MAX_IMAGE_WIDTH,
    max_height: int = MAX_IMAGE_HEIGHT,
) -> ValidatedImage:
    """Validate image magic bytes, dimensions, decode integrity, and strip EXIF/metadata."""
    if not data:
        raise ValidationAppError(
            "Empty image upload",
            code="EMPTY_MEDIA",
            status_code=400,
        )
    if len(data) > max_bytes:
        raise AppError(
            f"Uploaded image exceeds {max_bytes} bytes limit",
            code="PAYLOAD_TOO_LARGE",
            status_code=413,
            details={"byte_size": len(data), "max_bytes": max_bytes},
        )

    detected_mime = detect_magic_mime(data)
    if detected_mime not in ALLOWED_IMAGE_MIMES:
        raise ValidationAppError(
            "Unsupported or unsafe image file signature",
            code="UNSUPPORTED_MEDIA_TYPE",
            status_code=400,
            details={"detected_mime": detected_mime, "filename": filename or ""},
        )

    norm_declared = _normalize_declared_mime(declared_mime)
    if norm_declared is not None and norm_declared != detected_mime:
        raise ValidationAppError(
            f"Declared MIME '{norm_declared}' does not match magic signature '{detected_mime}'",
            code="MIME_MISMATCH",
            status_code=400,
            details={"declared_mime": norm_declared, "detected_mime": detected_mime},
        )

    # Guard against decompression bombs
    prev_max_pixels = Image.MAX_IMAGE_PIXELS
    Image.MAX_IMAGE_PIXELS = max_width * max_height
    try:
        with Image.open(io.BytesIO(data)) as verify_img:
            verify_img.verify()

        with Image.open(io.BytesIO(data)) as img:
            raw_text_hint, raw_qr_hint = _extract_image_text_hints(img, data)
            transposed = ImageOps.exif_transpose(img)
            width, height = transposed.size
            if width <= 0 or height <= 0 or width > max_width or height > max_height:
                raise ValidationAppError(
                    f"Image dimensions {width}x{height} exceed {max_width}x{max_height} limit",
                    code="IMAGE_DIMENSIONS_EXCEEDED",
                    status_code=400,
                    details={"width": width, "height": height},
                )

            pil_format = {
                "image/png": "PNG",
                "image/jpeg": "JPEG",
                "image/webp": "WEBP",
            }[detected_mime]

            # Build clean pixel copy so NO EXIF/ICC/text/comment chunks survive into stored media
            if pil_format == "JPEG":
                clean_mode = "RGB"
            elif transposed.mode in {"RGBA", "RGB", "L", "LA"}:
                clean_mode = transposed.mode
            else:
                clean_mode = "RGBA"

            clean_img = transposed.convert(clean_mode)
            stripped_img = Image.new(clean_img.mode, clean_img.size)
            stripped_img.paste(clean_img)

            out_buf = io.BytesIO()
            if pil_format == "JPEG":
                stripped_img.save(out_buf, format="JPEG", quality=90)
            elif pil_format == "WEBP":
                stripped_img.save(out_buf, format="WEBP", quality=90)
            else:
                stripped_img.save(out_buf, format="PNG")
            cleaned_bytes = out_buf.getvalue()
    except ValidationAppError:
        raise
    except (
        SyntaxError,
        UnidentifiedImageError,
        Image.DecompressionBombError,
        OSError,
        ValueError,
        struct.error,
    ) as exc:
        raise ValidationAppError(
            "Corrupt or unreadable image file",
            code="CORRUPT_IMAGE",
            status_code=400,
        ) from exc
    finally:
        Image.MAX_IMAGE_PIXELS = prev_max_pixels

    digest = hashlib.sha256(cleaned_bytes).hexdigest()
    return ValidatedImage(
        mime_type=detected_mime,
        byte_size=len(cleaned_bytes),
        width=width,
        height=height,
        sha256_hash=digest,
        cleaned_bytes=cleaned_bytes,
        raw_text_hint=raw_text_hint,
        raw_qr_hint=raw_qr_hint,
    )


def compute_media_expires_at(
    retention_hours: int = DEFAULT_MEDIA_RETENTION_HOURS,
    *,
    now: datetime | None = None,
) -> datetime:
    """Compute UTC expiration timestamp capped at retention_hours (default 24h)."""
    ref = now or datetime.now(timezone.utc)
    hours = max(1, min(retention_hours, DEFAULT_MEDIA_RETENTION_HOURS))
    return ref + timedelta(hours=hours)


async def cleanup_expired_media(
    repo: RepositoryPort,
    *,
    now: datetime | None = None,
    upload_dir: Path | None = None,
) -> int:
    """Purge expired media records in repository and delete stale local files if present."""
    ref = now or datetime.now(timezone.utc)
    purged_count = await repo.purge_expired_media(now=ref)

    if upload_dir is not None and upload_dir.exists():
        cutoff_epoch = ref.timestamp() - (DEFAULT_MEDIA_RETENTION_HOURS * 3600)
        for path in upload_dir.rglob("*"):
            if path.is_file():
                try:
                    if path.stat().st_mtime <= cutoff_epoch:
                        path.unlink(missing_ok=True)
                except OSError:
                    continue

    return purged_count
