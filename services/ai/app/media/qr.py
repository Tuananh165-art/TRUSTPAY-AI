"""Pure-Python EMVCo VietQR TLV parser + CRC-16/CCITT-FALSE verifier.

Never auto-opens URLs or initiates payments. Outputs DEMO_VIETQR_PREVIEW only.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.core.money import validate_vnd

try:  # Optional OpenCV QR code decoder
    import cv2  # type: ignore[import-not-found]
    import numpy as np  # type: ignore[import-not-found]
except ImportError:  # pragma: no cover - optional dependency
    cv2 = None
    np = None

NAPAS_VIETQR_AID = "A000000727"
VND_NUMERIC_CURRENCY = "704"
_URL_RE = re.compile(r"https?://", re.IGNORECASE)


def crc16_ccitt_false(data: bytes | str) -> int:
    """Compute CRC-16/CCITT-FALSE (poly=0x1021, init=0xFFFF, no reflection, xorout=0)."""
    raw = data.encode("utf-8") if isinstance(data, str) else data
    crc = 0xFFFF
    for byte in raw:
        crc ^= byte << 8
        for _ in range(8):
            if crc & 0x8000:
                crc = ((crc << 1) ^ 0x1021) & 0xFFFF
            else:
                crc = (crc << 1) & 0xFFFF
    return crc


def compute_emvco_crc16(payload_up_to_6304: str) -> str:
    """Return 4-char uppercase hex CRC-16/CCITT-FALSE for an EMVCo payload ending in '6304'."""
    return f"{crc16_ccitt_false(payload_up_to_6304):04X}"


def _encode_tlv(tag: str, value: str) -> str:
    if len(tag) != 2 or not tag.isdigit():
        raise ValueError(f"Invalid TLV tag: {tag!r}")
    if len(value) > 99:
        raise ValueError(f"TLV value too long for tag {tag}: {len(value)}")
    return f"{tag}{len(value):02d}{value}"


def build_vietqr_payload(
    *,
    bank_bin: str = "970436",
    account_no: str = "1012345678",
    amount_vnd: int | None = None,
    order_ref: str | None = None,
    merchant_name: str = "TECHVN GEAR SHOP",
    merchant_city: str = "HO CHI MINH",
    dynamic: bool = True,
    service_code: str = "QRIBFTTA",
) -> str:
    """Build a valid CRC-16 signed EMVCo VietQR payload string (for demo/testing)."""
    beneficiary = _encode_tlv("00", bank_bin) + _encode_tlv("01", account_no)
    tag38 = (
        _encode_tlv("00", NAPAS_VIETQR_AID)
        + _encode_tlv("01", beneficiary)
        + _encode_tlv("02", service_code)
    )
    parts = [
        _encode_tlv("00", "01"),
        _encode_tlv("01", "12" if dynamic else "11"),
        _encode_tlv("38", tag38),
        _encode_tlv("52", "5732"),
        _encode_tlv("53", VND_NUMERIC_CURRENCY),
    ]
    if amount_vnd is not None:
        amt = validate_vnd(amount_vnd, field_name="vietqr_amount_vnd")
        parts.append(_encode_tlv("54", str(amt)))
    parts.extend(
        [
            _encode_tlv("58", "VN"),
            _encode_tlv("59", merchant_name[:25]),
            _encode_tlv("60", merchant_city[:15]),
        ]
    )
    if order_ref:
        tag62 = _encode_tlv("08", order_ref[:25])
        parts.append(_encode_tlv("62", tag62))

    body_with_crc_prefix = "".join(parts) + "6304"
    return body_with_crc_prefix + compute_emvco_crc16(body_with_crc_prefix)


def parse_emvco_tlv(payload: str) -> dict[str, str]:
    """Parse an EMVCo TLV string into an ordered {tag: value} mapping with strict bounds checks."""
    if not payload or not isinstance(payload, str):
        raise ValueError("Empty EMVCo QR payload")
    text = payload.strip()
    tags: dict[str, str] = {}
    idx = 0
    n = len(text)
    while idx < n:
        if idx + 4 > n:
            raise ValueError(f"Truncated TLV header at offset {idx}")
        tag = text[idx : idx + 2]
        length_str = text[idx + 2 : idx + 4]
        if not (tag.isdigit() and length_str.isdigit()):
            raise ValueError(f"Non-numeric TLV tag/length at offset {idx}: {tag!r}/{length_str!r}")
        length = int(length_str)
        val_start = idx + 4
        val_end = val_start + length
        if val_end > n:
            raise ValueError(
                f"TLV value overflow for tag {tag} at offset {idx}: need {length}, have {n - val_start}"
            )
        tags[tag] = text[val_start:val_end]
        idx = val_end
    return tags


def _mask_account(value: str | None) -> str | None:
    if not value:
        return None
    s = value.strip()
    if len(s) <= 4:
        return "****"
    return f"****{s[-4:]}"


def _fold_ascii(text: str) -> str:
    norm = unicodedata.normalize("NFD", text)
    folded = "".join(ch for ch in norm if unicodedata.category(ch) != "Mn")
    return folded.replace("đ", "d").replace("Đ", "D").lower().strip()


class VietQRParseResult(BaseModel):
    detected: bool = False
    valid_tlv: bool = False
    crc_valid: bool = False
    expected_crc: str | None = None
    provided_crc: str | None = None
    point_of_initiation: Literal["11", "12"] | None = None
    qr_kind: Literal["static", "dynamic", "unknown"] = "unknown"
    napas_aid: str | None = None
    is_vietqr_napas: bool = False
    bank_bin: str | None = None
    masked_beneficiary_account: str | None = None
    service_code: str | None = None
    currency_code: str | None = None
    is_vnd_currency: bool = False
    amount_vnd: int | None = None
    merchant_name: str | None = None
    merchant_city: str | None = None
    order_ref: str | None = None
    raw_tags: dict[str, str] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)
    demo_label: Literal["DEMO_VIETQR_PREVIEW"] = "DEMO_VIETQR_PREVIEW"
    trust_class: Literal["UNTRUSTED_USER_MEDIA"] = "UNTRUSTED_USER_MEDIA"
    engine_mode: Literal["opencv_qr", "payload_parser", "none"] = "none"


class VietQRParser:
    """Decodes VietQR images (if OpenCV available) or raw EMVCo payloads via pure-Python TLV/CRC."""

    @property
    def has_opencv_qr(self) -> bool:
        return cv2 is not None and np is not None

    def _detect_qr_from_image(self, image_bytes: bytes) -> str | None:
        if not self.has_opencv_qr or cv2 is None or np is None:
            return None
        try:  # pragma: no cover - optional cv2 path
            arr = np.frombuffer(image_bytes, dtype=np.uint8)
            mat = cv2.imdecode(arr, cv2.IMREAD_COLOR)
            if mat is None:
                return None
            detector = cv2.QRCodeDetector()
            decoded, _, _ = detector.detectAndDecode(mat)
            if decoded and decoded.strip():
                return decoded.strip()
        except Exception:
            return None
        return None

    def parse_emvco_payload(
        self,
        payload: str,
        *,
        expected_amount_vnd: int | None = None,
        expected_merchant: str | None = None,
        engine_mode: Literal["opencv_qr", "payload_parser"] = "payload_parser",
    ) -> VietQRParseResult:
        """Parse and validate an EMVCo VietQR string, comparing optional expected amount/merchant."""
        trimmed = payload.strip()
        warnings: list[str] = []

        if _URL_RE.search(trimmed):
            warnings.append(
                "SUSPICIOUS_URL_IN_QR: QR chứa URL ngoài — hệ thống KHÔNG tự mở liên kết hoặc thanh toán."
            )

        try:
            tags = parse_emvco_tlv(trimmed)
        except ValueError as exc:
            warnings.append(f"INVALID_TLV: {exc}")
            return VietQRParseResult(
                detected=True,
                valid_tlv=False,
                crc_valid=False,
                warnings=warnings,
                engine_mode=engine_mode,
            )

        # CRC-16/CCITT-FALSE verification on tag 63
        provided_crc = tags.get("63")
        expected_crc: str | None = None
        crc_valid = False
        if provided_crc is None or len(provided_crc) != 4 or not trimmed.endswith("6304" + provided_crc):
            warnings.append("MISSING_OR_MISPLACED_CRC: Thiếu tag CRC (63) ở cuối mã VietQR.")
        else:
            body_for_crc = trimmed[:-4]
            expected_crc = compute_emvco_crc16(body_for_crc)
            crc_valid = expected_crc.upper() == provided_crc.upper()
            if not crc_valid:
                warnings.append(
                    f"INVALID_CRC: Mã kiểm tra CRC VietQR không khớp (nhận {provided_crc}, đúng {expected_crc})."
                )

        # Point of Initiation (tag 01)
        poi_raw = tags.get("01")
        poi: Literal["11", "12"] | None = poi_raw if poi_raw in ("11", "12") else None  # type: ignore[assignment]
        qr_kind: Literal["static", "dynamic", "unknown"] = (
            "static" if poi == "11" else "dynamic" if poi == "12" else "unknown"
        )

        # Merchant Account Info (tag 38 - NAPAS VietQR)
        napas_aid: str | None = None
        bank_bin: str | None = None
        masked_acct: str | None = None
        service_code: str | None = None
        is_vietqr_napas = False
        tag38_val = tags.get("38")
        if tag38_val:
            try:
                sub38 = parse_emvco_tlv(tag38_val)
                napas_aid = sub38.get("00")
                is_vietqr_napas = napas_aid == NAPAS_VIETQR_AID
                service_code = sub38.get("02")
                if "01" in sub38:
                    try:
                        benef = parse_emvco_tlv(sub38["01"])
                        bank_bin = benef.get("00")
                        masked_acct = _mask_account(benef.get("01"))
                    except ValueError:
                        masked_acct = _mask_account(sub38["01"])
            except ValueError:
                warnings.append("INVALID_TAG38_TLV: Thông tin tài khoản NAPAS (tag 38) không hợp lệ.")
        if not is_vietqr_napas:
            warnings.append(
                f"NON_NAPAS_AID: Mã QR không dùng NAPAS VietQR AID ({NAPAS_VIETQR_AID})."
            )

        # Currency (tag 53)
        currency_code = tags.get("53")
        is_vnd = currency_code == VND_NUMERIC_CURRENCY
        if currency_code is not None and not is_vnd:
            warnings.append(
                f"NON_VND_CURRENCY: Mã tiền tệ QR là '{currency_code}', không phải VND (704)."
            )

        # Amount (tag 54) -> strict integer VND
        amount_vnd: int | None = None
        raw_amount = tags.get("54")
        if raw_amount is None or not raw_amount.strip():
            warnings.append("MISSING_AMOUNT: Mã QR không có số tiền cố định (tag 54).")
        else:
            amt_str = raw_amount.strip()
            if not amt_str.isdigit():
                warnings.append(
                    f"INVALID_AMOUNT_FORMAT: Số tiền QR '{amt_str}' không phải số nguyên VND hợp lệ."
                )
            else:
                amount_vnd = validate_vnd(int(amt_str), field_name="vietqr_amount_vnd")

        if expected_amount_vnd is not None and amount_vnd is not None:
            exp_int = validate_vnd(expected_amount_vnd, field_name="expected_amount_vnd")
            if amount_vnd != exp_int:
                warnings.append(
                    f"AMOUNT_MISMATCH: Số tiền VietQR ({amount_vnd:,} ₫) lệch so với số tiền dự kiến ({exp_int:,} ₫)."
                )

        merchant_name = tags.get("59")
        merchant_city = tags.get("60")
        if expected_merchant and expected_merchant.strip() and merchant_name:
            exp_fold = _fold_ascii(expected_merchant)
            got_fold = _fold_ascii(merchant_name)
            if exp_fold not in got_fold and got_fold not in exp_fold:
                warnings.append(
                    f"MERCHANT_MISMATCH: Tên thụ hưởng QR ({merchant_name}) khác với merchant dự kiến ({expected_merchant.strip()})."
                )

        # Additional Data (tag 62): bill / ref / purpose
        order_ref: str | None = None
        tag62_val = tags.get("62")
        if tag62_val:
            try:
                sub62 = parse_emvco_tlv(tag62_val)
                order_ref = sub62.get("01") or sub62.get("05") or sub62.get("08")
            except ValueError:
                order_ref = tag62_val

        # Mask tag 38 raw value in returned raw_tags so beneficiary account is never exposed unmasked
        safe_tags: dict[str, Any] = dict(tags)
        if "38" in safe_tags and masked_acct:
            safe_tags["38"] = f"AID={napas_aid or '?'}|BIN={bank_bin or '?'}|ACCT={masked_acct}"

        return VietQRParseResult(
            detected=True,
            valid_tlv=True,
            crc_valid=crc_valid,
            expected_crc=expected_crc,
            provided_crc=provided_crc,
            point_of_initiation=poi,
            qr_kind=qr_kind,
            napas_aid=napas_aid,
            is_vietqr_napas=is_vietqr_napas,
            bank_bin=bank_bin,
            masked_beneficiary_account=masked_acct,
            service_code=service_code,
            currency_code=currency_code,
            is_vnd_currency=is_vnd,
            amount_vnd=amount_vnd,
            merchant_name=merchant_name,
            merchant_city=merchant_city,
            order_ref=order_ref,
            raw_tags={k: str(v) for k, v in safe_tags.items()},
            warnings=warnings,
            demo_label="DEMO_VIETQR_PREVIEW",
            trust_class="UNTRUSTED_USER_MEDIA",
            engine_mode=engine_mode,
        )

    def decode_from_image_or_payload(
        self,
        image_bytes: bytes | None = None,
        *,
        qr_payload: str | None = None,
        text_hint: str | None = None,
        expected_amount_vnd: int | None = None,
        expected_merchant: str | None = None,
    ) -> VietQRParseResult:
        """Decode QR from image via OpenCV if available, else test metadata/override payload."""
        if qr_payload and qr_payload.strip():
            return self.parse_emvco_payload(
                qr_payload.strip(),
                expected_amount_vnd=expected_amount_vnd,
                expected_merchant=expected_merchant,
                engine_mode="payload_parser",
            )

        if image_bytes:
            cv_decoded = self._detect_qr_from_image(image_bytes)
            if cv_decoded:
                return self.parse_emvco_payload(
                    cv_decoded,
                    expected_amount_vnd=expected_amount_vnd,
                    expected_merchant=expected_merchant,
                    engine_mode="opencv_qr",
                )

        if text_hint and text_hint.strip():
            return self.parse_emvco_payload(
                text_hint.strip(),
                expected_amount_vnd=expected_amount_vnd,
                expected_merchant=expected_merchant,
                engine_mode="payload_parser",
            )

        return VietQRParseResult(
            detected=False,
            valid_tlv=False,
            crc_valid=False,
            warnings=[],
            demo_label="DEMO_VIETQR_PREVIEW",
            trust_class="UNTRUSTED_USER_MEDIA",
            engine_mode="none",
        )
