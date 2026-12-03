"""Vietnamese Invoice / Receipt OCR service with PaddleOCR (PP-OCRv6) + DeepSeek + Gemini Multimodal Vision.

Supports:
1. Invoice & receipt extraction (merchant, line items, quantities, totals, table, guests, date).
2. General image handling (landscape, objects, products, screenshots): automatic classification as general_image with rich AI description & assessment, without hardcoded mock fallbacks.
3. Deterministic mock only for synthetic test cases (empty bytes / test hints).
"""

from __future__ import annotations

import asyncio
import io
import json
import re
import unicodedata
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.core.config import Settings, get_settings
from app.core.money import parse_vnd_text, validate_vnd

try:  # Optional OpenCV + PaddleX / PaddleOCR stack
    import cv2  # type: ignore[import-not-found]
    import numpy as np  # type: ignore[import-not-found]
    try:
        from paddlex import create_pipeline  # type: ignore[import-not-found]
    except ImportError:
        create_pipeline = None
    try:
        from paddleocr import PaddleOCR  # type: ignore[import-not-found]
    except ImportError:
        PaddleOCR = None
except ImportError:  # pragma: no cover - optional dependency
    cv2 = None
    np = None
    create_pipeline = None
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
    r"(?:c[uử?]a\s*h[aà?]ng|đ[oơ]n\s*v[iị]|shop|merchant|nh[aà]\s*b[aá]n)\s*[:\-]\s*(.+)",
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


class InvoiceItem(BaseModel):
    name: str
    quantity: float = 1.0
    unit_price_vnd: int | None = None
    line_total_vnd: int | None = None


class OCRField(BaseModel):
    field_name: str
    value: str
    amount_vnd: int | None = None
    confidence: float = Field(ge=0.0, le=1.0)
    provenance: str


class OCRResult(BaseModel):
    engine_mode: Literal["paddleocr", "mock_ocr", "paddleocr_deepseek", "gemini_vision", "unavailable"]
    image_category: Literal["invoice", "general_image"] = "invoice"
    ai_description: str | None = None
    ai_assessment: str | None = None
    merchant_name: str | None = None
    merchant_address: str | None = None
    merchant_phone: str | None = None
    amount_vnd: int | None = None
    order_ref: str | None = None
    invoice_date: str | None = None
    table_number: str | None = None
    guest_count: int | None = None
    items: list[InvoiceItem] = Field(default_factory=list)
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


def _build_deepseek_prompt(raw_texts: list[str]) -> str:
    text_bullets = "\n".join(f"- {t}" for t in raw_texts[:120])
    return (
        "Bạn là chuyên gia phân tích và bóc tách hình ảnh/hóa đơn tiếng Việt từ kết quả OCR.\n"
        "Dưới đây là các chuỗi văn bản OCR đọc được từ bức ảnh:\n"
        f"{text_bullets}\n\n"
        "Hãy phân tích và trả về DUY NHẤT một JSON hợp lệ (không kèm markdown) theo schema sau:\n"
        "{\n"
        '  "image_category": "invoice" | "general_image",\n'
        '  "description": "Mô tả ngắn gọn nội dung bức ảnh/văn bản bằng tiếng Việt",\n'
        '  "ai_assessment": "Đánh giá nội dung bức ảnh",\n'
        '  "merchant_name": "Tên quán hoặc cửa hàng nếu là hóa đơn, ngược lại null",\n'
        '  "merchant_address": "Địa chỉ cửa hàng hoặc null",\n'
        '  "merchant_phone": "Số điện thoại cửa hàng hoặc null",\n'
        '  "order_ref": "Số hóa đơn/mã đơn hoặc null",\n'
        '  "invoice_date": "Ngày lập (DD/MM/YYYY) hoặc null",\n'
        '  "table_number": "Số bàn nếu có hoặc null",\n'
        '  "guest_count": <int số lượng khách hoặc null>,\n'
        '  "items": [\n'
        "    {\n"
        '      "name": "Tên món ăn / sản phẩm",\n'
        '      "quantity": 1.0,\n'
        '      "unit_price_vnd": 40000,\n'
        '      "line_total_vnd": 40000\n'
        "    }\n"
        "  ],\n"
        '  "total_amount_vnd": <int tổng tiền thanh toán nếu là hóa đơn, ngược lại null>\n'
        "}\n"
        "LƯU Ý: Nếu văn bản không phải là hóa đơn/phiếu thanh toán/biên lai, hãy đặt image_category='general_image', "
        "total_amount_vnd=null, items=[], merchant_name=null. Tuyệt đối KHÔNG tự bịa số tiền hay tên quán nếu không có."
    )


def _build_ocr_result_from_deepseek(
    data: dict[str, Any],
    *,
    lines: list[tuple[str, float]],
    engine_mode: Literal["paddleocr_deepseek", "gemini_vision"] = "paddleocr_deepseek",
    expected_amount_vnd: int | None = None,
    expected_merchant: str | None = None,
) -> OCRResult:
    img_cat: Literal["invoice", "general_image"] = (
        "general_image" if str(data.get("image_category", "")).lower() == "general_image" else "invoice"
    )
    ai_desc = str(data.get("description") or "").strip() or None
    ai_assess = str(data.get("ai_assessment") or "").strip() or None

    if img_cat == "general_image":
        snippet = "\n".join(line for line, _ in lines)[:1500] if lines else (ai_desc or "")
        return OCRResult(
            engine_mode=engine_mode,
            image_category="general_image",
            ai_description=ai_desc or "Hình ảnh thông thường.",
            ai_assessment=ai_assess or "Hình ảnh không chứa hóa đơn hoặc mã QR thanh toán.",
            merchant_name=None,
            amount_vnd=None,
            order_ref=None,
            invoice_date=None,
            table_number=None,
            guest_count=None,
            items=[],
            fields=[],
            raw_snippet=snippet,
            mismatch_warnings=[],
            requires_user_review=False,
        )

    merchant_name = str(data.get("merchant_name") or "").strip() or None
    merchant_address = str(data.get("merchant_address") or "").strip() or None
    merchant_phone = str(data.get("merchant_phone") or "").strip() or None
    order_ref = str(data.get("order_ref") or "").strip() or None
    invoice_date = str(data.get("invoice_date") or "").strip() or None
    table_number = str(data.get("table_number") or "").strip() or None

    guest_count_raw = data.get("guest_count")
    guest_count: int | None = None
    if isinstance(guest_count_raw, (int, float)) and guest_count_raw > 0:
        guest_count = int(guest_count_raw)

    total_amount_vnd: int | None = None
    tot_raw = data.get("total_amount_vnd")
    if tot_raw is not None:
        try:
            total_amount_vnd = validate_vnd(tot_raw, field_name="total_amount_vnd")
        except Exception:
            total_amount_vnd = None

    items: list[InvoiceItem] = []
    for it in data.get("items") or []:
        if not isinstance(it, dict):
            continue
        iname = str(it.get("name") or "").strip()
        if not iname:
            continue
        iqty = 1.0
        try:
            iqty = float(it.get("quantity") or 1.0)
        except Exception:
            iqty = 1.0
        iu_price = None
        if it.get("unit_price_vnd") is not None:
            try:
                iu_price = validate_vnd(it["unit_price_vnd"], field_name="unit_price_vnd")
            except Exception:
                iu_price = None
        itot = None
        if it.get("line_total_vnd") is not None:
            try:
                itot = validate_vnd(it["line_total_vnd"], field_name="line_total_vnd")
            except Exception:
                itot = None
        items.append(
            InvoiceItem(
                name=iname,
                quantity=iqty,
                unit_price_vnd=iu_price,
                line_total_vnd=itot,
            )
        )

    if total_amount_vnd is None and items:
        sum_items = sum(it.line_total_vnd or 0 for it in items if it.line_total_vnd is not None)
        if sum_items > 0:
            total_amount_vnd = sum_items

    fields: list[OCRField] = []
    prov = f"ocr:{engine_mode}"
    if merchant_name:
        fields.append(
            OCRField(
                field_name="merchant_name",
                value=merchant_name,
                confidence=0.96,
                provenance=prov,
            )
        )
    if total_amount_vnd is not None:
        fields.append(
            OCRField(
                field_name="amount_vnd",
                value=str(total_amount_vnd),
                amount_vnd=total_amount_vnd,
                confidence=0.98,
                provenance=prov,
            )
        )
    if order_ref:
        fields.append(
            OCRField(
                field_name="order_ref",
                value=order_ref,
                confidence=0.95,
                provenance=prov,
            )
        )
    if invoice_date:
        fields.append(
            OCRField(
                field_name="invoice_date",
                value=invoice_date,
                confidence=0.95,
                provenance=prov,
            )
        )
    if table_number:
        fields.append(
            OCRField(
                field_name="table_number",
                value=table_number,
                confidence=0.95,
                provenance=prov,
            )
        )

    mismatch_warnings: list[str] = []
    if total_amount_vnd is None:
        mismatch_warnings.append(
            "MISSING_AMOUNT: Không trích xuất được số tiền VND từ ảnh hóa đơn."
        )
    elif expected_amount_vnd is not None:
        expected_int = validate_vnd(expected_amount_vnd, field_name="expected_amount_vnd")
        if total_amount_vnd != expected_int:
            mismatch_warnings.append(
                f"AMOUNT_MISMATCH: Số tiền hóa đơn ({_format_vnd(total_amount_vnd)}) "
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

    raw_snippet = "\n".join(line for line, _ in lines)[:1500] if lines else (ai_desc or "")
    return OCRResult(
        engine_mode=engine_mode,
        image_category="invoice",
        ai_description=ai_desc,
        ai_assessment=ai_assess,
        merchant_name=merchant_name,
        merchant_address=merchant_address,
        merchant_phone=merchant_phone,
        amount_vnd=total_amount_vnd,
        order_ref=order_ref,
        invoice_date=invoice_date,
        table_number=table_number,
        guest_count=guest_count,
        items=items,
        fields=fields,
        raw_snippet=raw_snippet,
        mismatch_warnings=mismatch_warnings,
    )


def parse_receipt_lines(
    lines: list[tuple[str, float]],
    *,
    engine_mode: Literal["paddleocr", "mock_ocr"],
    expected_amount_vnd: int | None = None,
    expected_merchant: str | None = None,
) -> OCRResult:
    """Parse OCR text lines using deterministic regex heuristics into structured receipt fields."""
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

    if merchant_name is None and lines:
        for first_line, first_conf in lines:
            line_str = first_line.strip()
            if len(line_str) >= 3 and not line_str.isdigit():
                if parse_vnd_text(line_str) is not None:
                    continue
                if any(
                    k in line_str.lower()
                    for k in (
                        "tổng",
                        "total",
                        "tiền",
                        "thanh toán",
                        "cộng",
                        "ngày",
                        "date",
                        "hóa đơn",
                        "bill",
                    )
                ):
                    continue
                merchant_name = line_str
                merchant_conf = max(0.65, first_conf - 0.1)
                break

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
    """Invoice/receipt OCR using OpenCV + PaddleOCR (PP-OCRv6) + DeepSeek & Gemini Multimodal Vision with fallback."""

    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings or get_settings()
        self._ocr_engine: Any = None

    @property
    def has_paddleocr(self) -> bool:
        return cv2 is not None and np is not None and (create_pipeline is not None or PaddleOCR is not None)

    def _get_ocr_engine(self) -> Any:
        if not self.has_paddleocr:
            return None
        if self._ocr_engine is None:
            if create_pipeline is not None:
                try:
                    self._ocr_engine = create_pipeline(pipeline="OCR", engine_config={"run_mode": "paddle"})
                except Exception:
                    self._ocr_engine = None
            if self._ocr_engine is None and PaddleOCR is not None:
                self._ocr_engine = PaddleOCR(lang=self._settings.OCR_LANG or "vi")
        return self._ocr_engine

    def _run_paddleocr(self, data: bytes) -> list[tuple[str, float]] | None:
        if cv2 is None or np is None or not data:
            return None
        try:
            engine = self._get_ocr_engine()
            if engine is None:
                return None
            arr = np.frombuffer(data, dtype=np.uint8)
            mat = cv2.imdecode(arr, cv2.IMREAD_COLOR)
            if mat is None:
                return None
            lines: list[tuple[str, float]] = []
            if hasattr(engine, "predict"):
                for result in engine.predict(mat):
                    for text, score in zip(result.get("rec_texts", []), result.get("rec_scores", [])):
                        text_val = str(text).strip()
                        if text_val:
                            lines.append((text_val, max(0.0, min(1.0, float(score)))))
            elif hasattr(engine, "ocr"):
                for block in engine.ocr(mat, cls=True) or []:
                    for entry in block or []:
                        if len(entry) >= 2 and isinstance(entry[1], (list, tuple)) and len(entry[1]) >= 2:
                            text_val = str(entry[1][0]).strip()
                            if text_val:
                                lines.append((text_val, max(0.0, min(1.0, float(entry[1][1])))))
            return lines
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

    def _analyze_with_gemini_vision(
        self, data: bytes, mime_type: str = "image/jpeg"
    ) -> dict[str, Any] | None:
        api_key = (self._settings.GEMINI_API_KEY or "").strip()
        if not api_key or not data:
            return None
        try:
            from google import genai
            from google.genai import types

            client = genai.Client(api_key=api_key, http_options={"api_version": "v1beta"})
            prompt = (
                "Bạn là trợ lý AI thông minh phân tích hình ảnh tiếng Việt cho TrustPay AI.\n"
                "Hãy xem bức ảnh và trả về DUY NHẤT một JSON hợp lệ (không kèm markdown hay giải thích) theo schema:\n"
                "{\n"
                '  "image_category": "invoice" | "general_image",\n'
                '  "description": "Mô tả chi tiết nội dung bức ảnh bằng tiếng Việt",\n'
                '  "ai_assessment": "Đánh giá nội dung bức ảnh và nhận diện đối tượng/hoàn cảnh",\n'
                '  "merchant_name": "Tên quán hoặc cửa hàng nếu là hóa đơn/biên lai, ngược lại null",\n'
                '  "merchant_address": "Địa chỉ hoặc null",\n'
                '  "merchant_phone": "Số điện thoại hoặc null",\n'
                '  "order_ref": "Số hóa đơn/mã đơn nếu có hoặc null",\n'
                '  "invoice_date": "Ngày hóa đơn nếu có hoặc null",\n'
                '  "table_number": "Số bàn nếu có hoặc null",\n'
                '  "guest_count": <int số khách nếu có, ngược lại null>,\n'
                '  "items": [\n'
                "    {\n"
                '      "name": "Tên món ăn/sản phẩm",\n'
                '      "quantity": 1.0,\n'
                '      "unit_price_vnd": 40000,\n'
                '      "line_total_vnd": 40000\n'
                "    }\n"
                "  ],\n"
                '  "total_amount_vnd": <int tổng tiền nếu là hóa đơn, ngược lại null>\n'
                "}\n"
                "Lưu ý: Nếu là ảnh thông thường (ảnh chụp phong cảnh, người, đồ vật, tài liệu thường không phải hóa đơn mua bán), "
                "hãy đặt image_category='general_image', total_amount_vnd=null, items=[], merchant_name=null. "
                "Tuyệt đối KHÔNG tự bịa số tiền hay tên cửa hàng nếu bức ảnh không có."
            )
            resp = client.models.generate_content(
                model=self._settings.GEMINI_DECISION_MODEL or "gemini-2.5-flash",
                contents=[
                    types.Part.from_bytes(data=data, mime_type=mime_type or "image/jpeg"),
                    prompt,
                ],
                config=types.GenerateContentConfig(response_mime_type="application/json"),
            )
            raw = resp.text or ""
            return json.loads(raw) if raw else None
        except Exception:
            return None

    def _parse_with_deepseek(self, lines: list[tuple[str, float]]) -> dict[str, Any] | None:
        api_key = (self._settings.DEEPSEEK_API_KEY or "").strip()
        if not api_key:
            return None
        try:
            from openai import OpenAI
            prompt = _build_deepseek_prompt([t for t, _ in lines])
            client = OpenAI(
                api_key=api_key,
                base_url=self._settings.DEEPSEEK_BASE_URL,
                timeout=min(self._settings.DEEPSEEK_TIMEOUT_SECONDS, 20.0),
            )
            resp = client.chat.completions.create(
                model=self._settings.DEEPSEEK_MODEL,
                messages=[{"role": "user", "content": prompt}],
                response_format={"type": "json_object"},
                temperature=0.1,
            )
            raw = resp.choices[0].message.content or ""
            return json.loads(raw) if raw else None
        except Exception:
            return None

    async def _parse_with_deepseek_async(
        self, lines: list[tuple[str, float]]
    ) -> dict[str, Any] | None:
        api_key = (self._settings.DEEPSEEK_API_KEY or "").strip()
        if not api_key:
            return None
        try:
            from openai import AsyncOpenAI
            prompt = _build_deepseek_prompt([t for t, _ in lines])
            client = AsyncOpenAI(
                api_key=api_key,
                base_url=self._settings.DEEPSEEK_BASE_URL,
                timeout=min(self._settings.DEEPSEEK_TIMEOUT_SECONDS, 20.0),
            )
            resp = await client.chat.completions.create(
                model=self._settings.DEEPSEEK_MODEL,
                messages=[{"role": "user", "content": prompt}],
                response_format={"type": "json_object"},
                temperature=0.1,
            )
            raw = resp.choices[0].message.content or ""
            return json.loads(raw) if raw else None
        except Exception:
            return None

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
        """Extract invoice fields synchronously using Gemini Vision / PaddleOCR + DeepSeek assistance or fallback."""
        _ = mime_type

        # 1. If explicit text hint is provided (e.g. from synthetic test fixture), parse it directly
        if text_hint and text_hint.strip():
            hint_lines = [(ln.strip(), 0.93) for ln in text_hint.splitlines() if ln.strip()]
            return parse_receipt_lines(
                hint_lines,
                engine_mode="mock_ocr",
                expected_amount_vnd=expected_amount_vnd,
                expected_merchant=expected_merchant,
            )

        # 2. Real image data: try Gemini Multimodal Vision first
        if data:
            gemini_data = self._analyze_with_gemini_vision(data, mime_type=mime_type) if self._settings.AI_PROVIDER_MODE == "real" else None
            if gemini_data:
                # If classified as general_image or has invoice data
                if (
                    str(gemini_data.get("image_category", "")).lower() == "general_image"
                    or gemini_data.get("items")
                    or gemini_data.get("total_amount_vnd")
                    or gemini_data.get("merchant_name")
                ):
                    return _build_ocr_result_from_deepseek(
                        gemini_data,
                        lines=[],
                        engine_mode="gemini_vision",
                        expected_amount_vnd=expected_amount_vnd,
                        expected_merchant=expected_merchant,
                    )

            # 3. Try PaddleOCR + DeepSeek
            paddle_lines = self._run_paddleocr(data)
            if paddle_lines:
                deepseek_data = self._parse_with_deepseek(paddle_lines) if self._settings.AI_PROVIDER_MODE == "real" else None
                if deepseek_data:
                    return _build_ocr_result_from_deepseek(
                        deepseek_data,
                        lines=paddle_lines,
                        engine_mode="paddleocr_deepseek",
                        expected_amount_vnd=expected_amount_vnd,
                        expected_merchant=expected_merchant,
                    )
                return parse_receipt_lines(
                    paddle_lines,
                    engine_mode="paddleocr",
                    expected_amount_vnd=expected_amount_vnd,
                    expected_merchant=expected_merchant,
                )

            # If real image data is provided but no text detected and Gemini didn't classify as invoice:
            return OCRResult(
                engine_mode="paddleocr" if paddle_lines is not None else "unavailable",
                image_category="general_image",
                ai_description="Không tìm thấy văn bản hóa đơn trên ảnh." if paddle_lines is not None else "Không thể phân tích ảnh lúc này.",
                ai_assessment="Vui lòng kiểm tra lại nội dung ảnh.",
                merchant_name=None,
                amount_vnd=None,
                items=[],
                fields=[],
                raw_snippet="",
                mismatch_warnings=[] if paddle_lines is not None else ["OCR_UNAVAILABLE"],
                requires_user_review=paddle_lines is None,
            )

        # 4. Synthetic test fallback (only when data is empty b"" and no text_hint)
        mock_lines = self._deterministic_lines(filename=filename, text_hint=text_hint)
        return parse_receipt_lines(
            mock_lines,
            engine_mode="mock_ocr",
            expected_amount_vnd=expected_amount_vnd,
            expected_merchant=expected_merchant,
        )

    async def extract_invoice_async(
        self,
        data: bytes,
        *,
        mime_type: str,
        filename: str | None = None,
        text_hint: str | None = None,
        expected_amount_vnd: int | None = None,
        expected_merchant: str | None = None,
    ) -> OCRResult:
        """Extract invoice fields asynchronously using non-blocking thread for PaddleOCR/Gemini and async DeepSeek client."""
        _ = mime_type

        # 1. If explicit text hint is provided (e.g. from synthetic test fixture), parse it directly
        if text_hint and text_hint.strip():
            hint_lines = [(ln.strip(), 0.93) for ln in text_hint.splitlines() if ln.strip()]
            return parse_receipt_lines(
                hint_lines,
                engine_mode="mock_ocr",
                expected_amount_vnd=expected_amount_vnd,
                expected_merchant=expected_merchant,
            )

        # 2. Real image data: try Gemini Multimodal Vision first
        if data:
            gemini_data = (await asyncio.to_thread(self._analyze_with_gemini_vision, data, mime_type)
                           if self._settings.AI_PROVIDER_MODE == "real" else None)
            if gemini_data:
                if (
                    str(gemini_data.get("image_category", "")).lower() == "general_image"
                    or gemini_data.get("items")
                    or gemini_data.get("total_amount_vnd")
                    or gemini_data.get("merchant_name")
                ):
                    return _build_ocr_result_from_deepseek(
                        gemini_data,
                        lines=[],
                        engine_mode="gemini_vision",
                        expected_amount_vnd=expected_amount_vnd,
                        expected_merchant=expected_merchant,
                    )

            # 3. Try PaddleOCR + DeepSeek
            paddle_lines = await asyncio.to_thread(self._run_paddleocr, data)
            if paddle_lines:
                deepseek_data = (await self._parse_with_deepseek_async(paddle_lines)
                                 if self._settings.AI_PROVIDER_MODE == "real" else None)
                if deepseek_data:
                    return _build_ocr_result_from_deepseek(
                        deepseek_data,
                        lines=paddle_lines,
                        engine_mode="paddleocr_deepseek",
                        expected_amount_vnd=expected_amount_vnd,
                        expected_merchant=expected_merchant,
                    )
                return parse_receipt_lines(
                    paddle_lines,
                    engine_mode="paddleocr",
                    expected_amount_vnd=expected_amount_vnd,
                    expected_merchant=expected_merchant,
                )

            # Real image with no text detected: general_image
            return OCRResult(
                engine_mode="paddleocr" if paddle_lines is not None else "unavailable",
                image_category="general_image",
                ai_description="Không tìm thấy văn bản hóa đơn trên ảnh." if paddle_lines is not None else "Không thể phân tích ảnh lúc này.",
                ai_assessment="Vui lòng kiểm tra lại nội dung ảnh.",
                merchant_name=None,
                amount_vnd=None,
                items=[],
                fields=[],
                raw_snippet="",
                mismatch_warnings=[] if paddle_lines is not None else ["OCR_UNAVAILABLE"],
                requires_user_review=paddle_lines is None,
            )

        # 4. Synthetic test fallback (only when data is empty b"" and no text_hint)
        mock_lines = self._deterministic_lines(filename=filename, text_hint=text_hint)
        return parse_receipt_lines(
            mock_lines,
            engine_mode="mock_ocr",
            expected_amount_vnd=expected_amount_vnd,
            expected_merchant=expected_merchant,
        )
