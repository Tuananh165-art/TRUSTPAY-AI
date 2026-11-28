"""Vietnamese Invoice / Receipt OCR service with PaddleOCR + deterministic fallback."""

from __future__ import annotations

import io
import re
import unicodedata
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.core.config import Settings, get_settings
from app.core.money import parse_vnd_text, validate_vnd

try:  # Optional OpenCV + PaddleOCR stack
    import cv2  # type: ignore[import-not-found]
    import numpy as np  # type: ignore[import-not-found]
    from paddleocr import PaddleOCR  # type: ignore[import-not-found]
except ImportError:  # pragma: no cover - optional dependency
    cv2 = None
    np = None
    PaddleOCR = None


_DEFAULT_MOCK_RECEIPT = "\n".join(
    [
        "Cửa hàng: TechVN Gear Shop",
        "Mã đơn: ORD-DEMO-202611",
        "Ngày: 28/11/2026",
        "Sản phẩm: Bàn phím cơ KB-MECH-01",
        "Tổng cộng: 1.230.000 đ",
    ]
)

_FILENAME_MOCK_RECEIPTS: tuple[tuple[tuple[str, ...], str], ...] = (
    (
        ("mismatch", "lech", "1510", "pro"),
        "\n".join(
            [
                "Cửa hàng: TechVN Gear Shop",
                "Mã đơn: ORD-PRO-02",
                "Ngày: 28/11/2026",
                "Tổng cộng: 1.510.000 đ",
            ]
        ),
    ),
    (
        ("compact", "890", "915"),
        "\n".join(
            [
                "Cửa hàng: TechVN Gear Shop",
                "Mã đơn: ORD-COMPACT-03",
                "Ngày: 28/11/2026",
                "Tổng cộng: 915.000 đ",
            ]
        ),
    ),
)

_MERCHANT_RE = re.compile(
    r"(?:c[uử]a\s*h[aà]ng|đ[oơ]n\s*v[iị]|shop|merchant|nh[aà]\s*b[aá]n)\s*[:\-]\s*(.+)",
    re.IGNORECASE,
)
_ORDER_REF_RE = re.compile(
    r"(?:m[aã]\s*(?:đ[oơ]n|gd|hđ|tham\s*chi[eế]u)|order(?:\s*ref)?|s[oố]\s*hđ|ref)\s*[:\-]\s*([A-Za-z0-9._-]+)",
    re.IGNORECASE,
)
_DATE_RE = re.compile(
    r"(?:ng[aà]y|date)\s*[:\-]\s*(\d{1,2}[/-]\d{1,2}[/-]\d{2,4}|\d{4}[/-]\d{1,2}[/-]\d{1,2})",
    re.IGNORECASE,
)
_FALLBACK_DATE_RE = re.compile(r"\b(\d{1,2}[/-]\d{1,2}[/-]\d{4}|\d{4}-\d{2}-\d{2})\b")
_TOTAL_LINE_RE = re.compile(
    r"(?:t[oổ]ng\s*c[oộ]ng|th[aà]nh\s*ti[eề]n|thanh\s*to[aá]n|s[oố]\s*ti[eề]n|total(?:\s*amount)?)\s*[:\-]?\s*(.+)",
    re.IGNORECASE,
)


class OCRField(BaseModel):
    field_name: Literal["merchant_name", "amount_vnd", "order_ref", "invoice_date"]
    value: str
    amount_vnd: int | None = None
    confidence: float = Field(ge=0.0, le=1.0)
    provenance: str


class OCRResult(BaseModel):
    engine_mode: Literal["paddleocr", "mock_ocr"]
    merchant_name: str | None = None
    amount_vnd: int | None = None
    order_ref: str | None = None
    invoice_date: str | None = None
    fields: list[OCRField] = Field(default_factory=list)
    raw_snippet: str = ""
    mismatch_warnings: list[str] = Field(default_factory=list)
    trust_class: Literal["UNTRUSTED_USER_MEDIA"] = "UNTRUSTED_USER_MEDIA"
    requires_user_review: bool = True


def _fold_vi(text: str) -> str:
    norm = unicodedata.normalize("NFD", text)
    folded = "".join(ch for ch in norm if unicodedata.category(ch) != "Mn")
    return folded.replace("đ", "d").replace("Đ", "D").lower().strip()


def _format_vnd(amount: int) -> str:
    return f"{amount:,}".replace(",", ".") + " ₫"


def parse_receipt_lines(
    lines: list[tuple[str, float]],
    *,
    engine_mode: Literal["paddleocr", "mock_ocr"],
    expected_amount_vnd: int | None = None,
    expected_merchant: str | None = None,
) -> OCRResult:
    """Parse OCR text lines into structured receipt fields + mismatch warnings."""
    merchant_name: str | None = None
    merchant_conf = 0.0
    amount_vnd: int | None = None
    amount_conf = 0.0
    order_ref: str | None = None
    order_conf = 0.0
    invoice_date: str | None = None
    date_conf = 0.0

    for raw_line, conf in lines:
        line = unicodedata.normalize("NFC", raw_line).strip()
        if not line:
            continue

        if merchant_name is None:
            m_merch = _MERCHANT_RE.search(line)
            if m_merch:
                merchant_name = m_merch.group(1).strip()
                merchant_conf = conf

        if order_ref is None:
            m_ord = _ORDER_REF_RE.search(line)
            if m_ord:
                order_ref = m_ord.group(1).strip()
                order_conf = conf

        if invoice_date is None:
            m_dt = _DATE_RE.search(line) or _FALLBACK_DATE_RE.search(line)
            if m_dt:
                invoice_date = m_dt.group(1).strip()
                date_conf = conf

        m_tot = _TOTAL_LINE_RE.search(line)
        if m_tot:
            parsed = parse_vnd_text(m_tot.group(1))
            if parsed is not None:
                amount_vnd = validate_vnd(parsed, field_name="ocr_amount_vnd")
                amount_conf = conf

    # Fallback amount scan across lines if no explicit "Tổng cộng" header matched
    if amount_vnd is None:
        candidates: list[tuple[int, float]] = []
        for raw_line, conf in lines:
            if any(k in raw_line.lower() for k in ("ngày", "date", "mã đơn", "order")):
                continue
            parsed = parse_vnd_text(raw_line)
            if parsed is not None and parsed >= 1000:
                candidates.append((parsed, conf))
        if candidates:
            amount_vnd, amount_conf = max(candidates, key=lambda item: item[0])

    # Fallback merchant: first non-numeric header line
    if merchant_name is None and lines:
        first_line, first_conf = lines[0]
        if len(first_line.strip()) >= 3 and not first_line.strip().isdigit():
            merchant_name = first_line.strip()
            merchant_conf = max(0.65, first_conf - 0.1)

    fields: list[OCRField] = []
    prov = f"ocr:{engine_mode}"
    if merchant_name is not None:
        fields.append(
            OCRField(
                field_name="merchant_name",
                value=merchant_name,
                confidence=round(merchant_conf, 2),
                provenance=prov,
            )
        )
    if amount_vnd is not None:
        fields.append(
            OCRField(
                field_name="amount_vnd",
                value=str(amount_vnd),
                amount_vnd=amount_vnd,
                confidence=round(amount_conf, 2),
                provenance=prov,
            )
        )
    if order_ref is not None:
        fields.append(
            OCRField(
                field_name="order_ref",
                value=order_ref,
                confidence=round(order_conf, 2),
                provenance=prov,
            )
        )
    if invoice_date is not None:
        fields.append(
            OCRField(
                field_name="invoice_date",
                value=invoice_date,
                confidence=round(date_conf, 2),
                provenance=prov,
            )
        )

    mismatch_warnings: list[str] = []
    if amount_vnd is None:
        mismatch_warnings.append(
            "MISSING_AMOUNT: Không trích xuất được số tiền VND từ ảnh hóa đơn."
        )
    elif expected_amount_vnd is not None:
        expected_int = validate_vnd(expected_amount_vnd, field_name="expected_amount_vnd")
        if amount_vnd != expected_int:
            mismatch_warnings.append(
                f"AMOUNT_MISMATCH: Số tiền hóa đơn ({_format_vnd(amount_vnd)}) "
                f"khác với số tiền dự kiến ({_format_vnd(expected_int)})."
            )

    if expected_merchant and expected_merchant.strip():
        if not merchant_name:
            mismatch_warnings.append(
                f"MERCHANT_MISSING: Không đọc được tên cửa hàng (kỳ vọng: {expected_merchant.strip()})."
            )
        else:
            exp_fold = _fold_vi(expected_merchant)
            got_fold = _fold_vi(merchant_name)
            if exp_fold not in got_fold and got_fold not in exp_fold:
                mismatch_warnings.append(
                    f"MERCHANT_MISMATCH: Tên cửa hàng trên ảnh ({merchant_name}) "
                    f"khác với merchant dự kiến ({expected_merchant.strip()})."
                )

    raw_snippet = "\n".join(line for line, _ in lines)[:1200]
    return OCRResult(
        engine_mode=engine_mode,
        merchant_name=merchant_name,
        amount_vnd=amount_vnd,
        order_ref=order_ref,
        invoice_date=invoice_date,
        fields=fields,
        raw_snippet=raw_snippet,
        mismatch_warnings=mismatch_warnings,
    )


class InvoiceOCRService:
    """Invoice/receipt OCR using OpenCV + PaddleOCR (vi) when available, else deterministic fallback."""

    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings or get_settings()
        self._ocr_engine: Any = None

    @property
    def has_paddleocr(self) -> bool:
        return cv2 is not None and np is not None and PaddleOCR is not None

    def _get_ocr_engine(self) -> Any:
        if not self.has_paddleocr or self._settings.AI_PROVIDER_MODE == "mock":
            return None
        if self._ocr_engine is None:
            lang = self._settings.OCR_LANG or "vi"
            self._ocr_engine = PaddleOCR(use_angle_cls=True, lang=lang, show_log=False)
        return self._ocr_engine

    def _run_paddleocr(self, data: bytes) -> list[tuple[str, float]] | None:
        engine = self._get_ocr_engine()
        if engine is None or cv2 is None or np is None:
            return None
        try:  # pragma: no cover - optional heavy ML path
            arr = np.frombuffer(data, dtype=np.uint8)
            mat = cv2.imdecode(arr, cv2.IMREAD_COLOR)
            if mat is None:
                return None
            raw_res = engine.ocr(mat, cls=True)
            lines: list[tuple[str, float]] = []
            for block in raw_res or []:
                for entry in block or []:
                    if len(entry) >= 2 and isinstance(entry[1], (list, tuple)) and len(entry[1]) >= 2:
                        text_val = str(entry[1][0]).strip()
                        conf_val = float(entry[1][1])
                        if text_val:
                            lines.append((text_val, max(0.0, min(1.0, conf_val))))
            return lines or None
        except Exception:
            return None

    def _deterministic_lines(
        self,
        *,
        filename: str | None = None,
        text_hint: str | None = None,
    ) -> list[tuple[str, float]]:
        if text_hint and text_hint.strip():
            return [(ln.strip(), 0.93) for ln in text_hint.splitlines() if ln.strip()]

        fname = (filename or "").lower()
        for keys, template in _FILENAME_MOCK_RECEIPTS:
            if any(k in fname for k in keys):
                return [(ln.strip(), 0.91) for ln in template.splitlines() if ln.strip()]

        return [(ln.strip(), 0.90) for ln in _DEFAULT_MOCK_RECEIPT.splitlines() if ln.strip()]

    def extract_invoice(
        self,
        data: bytes,
        *,
        mime_type: str,
        filename: str | None = None,
        text_hint: str | None = None,
        expected_amount_vnd: int | None = None,
        expected_merchant: str | None = None,
    ) -> OCRResult:
        """Extract invoice fields from image bytes and compute mismatch warnings."""
        _ = mime_type
        paddle_lines = self._run_paddleocr(data)
        if paddle_lines:
            return parse_receipt_lines(
                paddle_lines,
                engine_mode="paddleocr",
                expected_amount_vnd=expected_amount_vnd,
                expected_merchant=expected_merchant,
            )

        mock_lines = self._deterministic_lines(filename=filename, text_hint=text_hint)
        return parse_receipt_lines(
            mock_lines,
            engine_mode="mock_ocr",
            expected_amount_vnd=expected_amount_vnd,
            expected_merchant=expected_merchant,
        )
