"""Media validation, Vietnamese STT, Invoice OCR, and EMVCo VietQR parsing."""

from app.media.stt import STTResult, VietnameseSTTService, normalize_vietnamese_spoken_text
from app.media.ocr import InvoiceOCRService, OCRField, OCRResult
from app.media.qr import (
    VietQRParseResult,
    VietQRParser,
    build_vietqr_payload,
    compute_emvco_crc16,
    crc16_ccitt_false,
    parse_emvco_tlv,
)
from app.media.validators import (
    ALLOWED_AUDIO_MIMES,
    ALLOWED_IMAGE_MIMES,
    MAX_AUDIO_SECONDS,
    MAX_IMAGE_HEIGHT,
    MAX_IMAGE_WIDTH,
    MAX_UPLOAD_BYTES,
    ValidatedAudio,
    ValidatedImage,
    cleanup_expired_media,
    compute_media_expires_at,
    detect_magic_mime,
    validate_and_sanitize_image_upload,
    validate_audio_upload,
)

__all__ = [
    "ALLOWED_AUDIO_MIMES",
    "ALLOWED_IMAGE_MIMES",
    "InvoiceOCRService",
    "MAX_AUDIO_SECONDS",
    "MAX_IMAGE_HEIGHT",
    "MAX_IMAGE_WIDTH",
    "MAX_UPLOAD_BYTES",
    "OCRField",
    "OCRResult",
    "STTResult",
    "ValidatedAudio",
    "ValidatedImage",
    "VietQRParseResult",
    "VietQRParser",
    "VietnameseSTTService",
    "build_vietqr_payload",
    "cleanup_expired_media",
    "compute_emvco_crc16",
    "compute_media_expires_at",
    "crc16_ccitt_false",
    "detect_magic_mime",
    "normalize_vietnamese_spoken_text",
    "parse_emvco_tlv",
    "validate_and_sanitize_image_upload",
    "validate_audio_upload",
]
