"""Vietnamese Speech-to-Text service + deterministic currency/number post-normalizer."""

from __future__ import annotations

import io
import re
import struct
import unicodedata
from typing import Literal

from pydantic import BaseModel, Field

from app.core.config import Settings, get_settings
from app.core.money import parse_vnd_text, validate_vnd

try:  # Optional CPU Whisper inference
    from faster_whisper import WhisperModel  # type: ignore[import-not-found]
except ImportError:  # pragma: no cover - optional dependency
    WhisperModel = None  # type: ignore[assignment,misc]


_DIGIT_WORDS: dict[str, int] = {
    "khong": 0,
    "linh": 0,
    "le": 0,
    "mot": 1,
    "một": 1,
    "mốt": 1,
    "hai": 2,
    "ba": 3,
    "bon": 4,
    "tu": 4,
    "nam": 5,
    "lam": 5,
    "nham": 5,
    "sau": 6,
    "bay": 7,
    "tam": 8,
    "chin": 9,
    "muoi": 10,
}

_MAGNITUDE_WORDS: dict[str, int] = {
    "ty": 1_000_000_000,
    "trieu": 1_000_000,
    "cu": 1_000_000,
    "nghin": 1_000,
    "ngan": 1_000,
}

_SPOKEN_TOKEN_SET: frozenset[str] = frozenset(
    set(_DIGIT_WORDS)
    | set(_MAGNITUDE_WORDS)
    | {"tram", "chuc", "ruoi", "dong", "vnd", "d"}
)

_FILENAME_MOCK_HINTS: tuple[tuple[tuple[str, ...], str], ...] = (
    (
        ("over_budget", "vuot_han_muc", "pro_02", "kb_pro"),
        "Tôi muốn mua bàn phím KB PRO giá một triệu sáu trăm nghìn đồng",
    ),
    (
        ("keyboard", "ban_phim", "shopping", "mua"),
        "Tìm giúp tôi bàn phím cơ giá dưới một triệu năm trăm nghìn đồng",
    ),
    (
        ("finance", "chi_tieu", "ngan_sach", "budget"),
        "Kiểm tra ngân sách tháng này còn bao nhiêu tiền",
    ),
    (
        ("reminder", "nhac", "lich", "task"),
        "Nhắc tôi nhận hàng lúc 18 giờ ngày mai",
    ),
)


class STTResult(BaseModel):
    transcript: str
    raw_transcript: str
    confidence: float = Field(ge=0.0, le=1.0)
    duration_seconds: float = Field(ge=0.0)
    amount_vnd_hint: int | None = None
    engine_mode: Literal["faster-whisper", "mock_stt"]
    language: str = "vi"
    requires_user_review: bool = True
    trust_class: Literal["UNTRUSTED_USER_MEDIA"] = "UNTRUSTED_USER_MEDIA"
    warnings: list[str] = Field(default_factory=list)


def _strip_vi_accents(text: str) -> str:
    norm = unicodedata.normalize("NFD", text)
    folded = "".join(ch for ch in norm if unicodedata.category(ch) != "Mn")
    return folded.replace("đ", "d").replace("Đ", "D")


def extract_wav_info_comment(data: bytes) -> str | None:
    """Scan RIFF/WAVE LIST->INFO chunks for ICMT or INAM UTF-8 text (used in deterministic tests)."""
    if len(data) < 12 or data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        return None
    pos = 12
    limit = len(data)
    while pos + 8 <= limit:
        chunk_id = data[pos : pos + 4]
        chunk_size = struct.unpack_from("<I", data, pos + 4)[0]
        payload_start = pos + 8
        payload_end = min(payload_start + chunk_size, limit)
        if chunk_id == b"LIST" and payload_start + 4 <= payload_end:
            list_type = data[payload_start : payload_start + 4]
            if list_type == b"INFO":
                sub_pos = payload_start + 4
                while sub_pos + 8 <= payload_end:
                    sub_id = data[sub_pos : sub_pos + 4]
                    sub_size = struct.unpack_from("<I", data, sub_pos + 4)[0]
                    sub_start = sub_pos + 8
                    sub_end = min(sub_start + sub_size, payload_end)
                    if sub_id in (b"ICMT", b"INAM"):
                        raw_text = (
                            data[sub_start:sub_end]
                            .rstrip(b"\x00")
                            .decode("utf-8", errors="ignore")
                            .strip()
                        )
                        if raw_text:
                            return raw_text
                    sub_pos = sub_start + sub_size + (sub_size & 1)
        pos = payload_start + chunk_size + (chunk_size & 1)
    return None


def _parse_under_thousand(tokens: list[str]) -> int | None:
    """Parse Vietnamese number tokens < 1000 (e.g., 'nam tram hai muoi lam' -> 525)."""
    if not tokens:
        return None
    total = 0
    current = 0
    saw_number = False
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        if tok.isdigit():
            current += int(tok)
            saw_number = True
        elif tok == "tram":
            if current == 0:
                current = 1
            total += current * 100
            current = 0
            saw_number = True
        elif tok in {"muoi", "chuc"}:
            if tok == "muoi" and current == 0:
                current = 1
            elif tok == "chuc" and current == 0:
                current = 1
            total += current * 10
            current = 0
            saw_number = True
        elif tok in _DIGIT_WORDS:
            val = _DIGIT_WORDS[tok]
            if val == 10:
                if current == 0:
                    total += 10
                else:
                    total += current * 10
                    current = 0
            else:
                current += val
            saw_number = True
        i += 1
    if not saw_number:
        return None
    return total + current


def _parse_spoken_vn_currency(tokens: list[str]) -> int | None:
    """Convert a sequence of Vietnamese spoken number/unit tokens into integer VND."""
    if not tokens:
        return None
    has_currency_unit = any(t in _MAGNITUDE_WORDS or t in {"dong", "vnd", "d"} for t in tokens)
    if not has_currency_unit:
        return None

    clean_tokens = [t for t in tokens if t not in {"dong", "vnd", "d"}]
    if not clean_tokens:
        return None

    total = 0
    buffer: list[str] = []
    last_magnitude: int | None = None

    for tok in clean_tokens:
        if tok in _MAGNITUDE_WORDS:
            mag = _MAGNITUDE_WORDS[tok]
            if buffer:
                part = _parse_under_thousand(buffer)
                if part is None:
                    return None
            else:
                part = 1
            total += part * mag
            buffer = []
            last_magnitude = mag
        elif tok == "ruoi":
            if last_magnitude is not None:
                total += last_magnitude // 2
            elif buffer:
                part = _parse_under_thousand(buffer)
                if part is not None:
                    total += part
                buffer = []
        else:
            buffer.append(tok)

    if buffer:
        tail = _parse_under_thousand(buffer)
        if tail is None:
            return None
        if last_magnitude is not None and tail < 10 and last_magnitude >= 1_000_000:
            # e.g., "một triệu năm" -> 1_500_000
            total += tail * (last_magnitude // 10)
        elif last_magnitude is not None and tail < 100 and last_magnitude == 1_000_000 and len(buffer) == 1:
            total += tail * 100_000
        else:
            total += tail

    if total <= 0:
        return None
    return validate_vnd(total, field_name="stt_amount_vnd")


def _format_vnd_dots(amount: int) -> str:
    return f"{amount:,}".replace(",", ".") + " đồng"


def normalize_vietnamese_spoken_text(text: str) -> tuple[str, int | None]:
    """Normalize spoken Vietnamese numbers/currency phrases and extract integer VND hint."""
    if not text:
        return "", None

    cleaned = unicodedata.normalize("NFC", text).strip()

    # First check explicit numeric patterns like "1,5 triệu", "1tr5", "1.500.000đ"
    explicit_amount = parse_vnd_text(cleaned)

    # Scan word spans for spoken Vietnamese currency phrases like "một triệu năm trăm nghìn đồng"
    words = cleaned.split()
    folded_words = [_strip_vi_accents(w.strip(".,!?;:\"'()")).lower() for w in words]

    best_amount: int | None = explicit_amount
    out_parts: list[str] = []
    idx = 0
    while idx < len(words):
        if folded_words[idx] in _SPOKEN_TOKEN_SET and folded_words[idx] not in {"dong", "vnd", "d"}:
            end = idx
            while end < len(words) and folded_words[end] in _SPOKEN_TOKEN_SET:
                end += 1
            span = folded_words[idx:end]
            prev_is_num = idx > 0 and bool(re.fullmatch(r"\d+(?:[.,]\d+)*", folded_words[idx - 1]))
            has_spoken_num = any(
                t in _DIGIT_WORDS or t in {"tram", "muoi", "chuc"} or t.isdigit()
                for t in span
            )
            # Require a spoken number + magnitude word, and never split a preceding digit like "1,5 triệu"
            if not prev_is_num and has_spoken_num and any(t in _MAGNITUDE_WORDS for t in span):
                parsed = _parse_spoken_vn_currency(span)
                if parsed is not None:
                    if best_amount is None:
                        best_amount = parsed
                    # Preserve trailing punctuation from final word in span
                    trailing = ""
                    m_punct = re.search(r"([.,!?;:]+)$", words[end - 1])
                    if m_punct:
                        trailing = m_punct.group(1)
                    out_parts.append(_format_vnd_dots(parsed) + trailing)
                    idx = end
                    continue
        out_parts.append(words[idx])
        idx += 1

    normalized_text = " ".join(out_parts)

    # Also normalize decimal "1,5 triệu" -> "1.500.000 đồng" in text if explicit_amount exists and wasn't replaced
    if best_amount is None:
        best_amount = parse_vnd_text(normalized_text)
    if explicit_amount is not None:
        normalized_text = re.sub(
            r"(?<!\d)(\d+[.,]\d+)\s*(triệu|trieu|tr)\b(\s*đồng)?",
            lambda m: _format_vnd_dots(parse_vnd_text(m.group(0)) or explicit_amount),
            normalized_text,
            flags=re.IGNORECASE,
        )
        best_amount = parse_vnd_text(normalized_text) or explicit_amount

    return normalized_text, best_amount


class VietnameseSTTService:
    """Vietnamese Speech-to-Text service with faster-whisper + deterministic offline fallback."""

    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings or get_settings()
        self._model: object | None = None

    @property
    def has_faster_whisper(self) -> bool:
        return WhisperModel is not None

    def _get_whisper_model(self) -> object | None:
        if WhisperModel is None or self._settings.AI_PROVIDER_MODE == "mock":
            return None
        if self._model is None:
            model_name = self._settings.STT_MODEL or "base"
            self._model = WhisperModel(model_name, device="cpu", compute_type="int8")
        return self._model

    def _deterministic_transcript(
        self,
        data: bytes,
        *,
        mime_type: str,
        filename: str | None = None,
    ) -> tuple[str, float]:
        if mime_type == "audio/wav":
            wav_comment = extract_wav_info_comment(data)
            if wav_comment:
                return wav_comment, 0.94

        fname = (filename or "").lower()
        for keys, phrase in _FILENAME_MOCK_HINTS:
            if any(k in fname for k in keys):
                return phrase, 0.91

        return "Tôi muốn tìm bàn phím cơ tầm một triệu năm trăm nghìn đồng", 0.88

    def transcribe_audio(
        self,
        data: bytes,
        *,
        mime_type: str,
        filename: str | None = None,
        duration_seconds: float | None = None,
        locale: str = "vi-VN",
    ) -> STTResult:
        """Transcribe Vietnamese audio bytes; always marks requires_user_review=True & UNTRUSTED_USER_MEDIA."""
        dur = float(duration_seconds or 0.0)
        warnings: list[str] = []
        raw_transcript = ""
        confidence = 0.88
        engine_mode: Literal["faster-whisper", "mock_stt"] = "mock_stt"

        whisper_model = self._get_whisper_model()
        if whisper_model is not None:  # pragma: no cover - optional heavy ML path
            try:
                segments, info = whisper_model.transcribe(
                    io.BytesIO(data),
                    language="vi",
                    beam_size=3,
                    vad_filter=True,
                )
                seg_list = list(segments)
                raw_transcript = " ".join(seg.text.strip() for seg in seg_list if seg.text).strip()
                if seg_list:
                    avg_logprob = sum(getattr(s, "avg_logprob", -0.3) for s in seg_list) / len(seg_list)
                    confidence = round(max(0.1, min(0.99, 1.0 + avg_logprob * 0.5)), 2)
                dur = round(float(getattr(info, "duration", dur) or dur), 3)
                engine_mode = "faster-whisper"
            except Exception as exc:
                warnings.append(f"STT_FALLBACK_TO_MOCK: {type(exc).__name__}")
                raw_transcript = ""

        if not raw_transcript:
            raw_transcript, confidence = self._deterministic_transcript(
                data, mime_type=mime_type, filename=filename
            )
            engine_mode = "mock_stt"

        normalized, amount_hint = normalize_vietnamese_spoken_text(raw_transcript)
        return STTResult(
            transcript=normalized,
            raw_transcript=raw_transcript,
            confidence=confidence,
            duration_seconds=dur,
            amount_vnd_hint=amount_hint,
            engine_mode=engine_mode,
            language=locale.split("-", 1)[0] or "vi",
            requires_user_review=True,
            trust_class="UNTRUSTED_USER_MEDIA",
            warnings=warnings,
        )
