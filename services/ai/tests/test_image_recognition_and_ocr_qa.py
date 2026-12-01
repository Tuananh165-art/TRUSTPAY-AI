"""Independent QA & Audit test suite for TRUSTPAY-AI (M1+M2).

Covers:
Case 1: Real receipt OCR extraction (Gemini Vision / PaddleOCR + DeepSeek).
Case 2: Incomplete invoice missing merchant/order_ref (strictly null/empty, never TechVN mock).
Case 3: General image classification (landscape/object -> general_image, description + assessment, amount is None).
Case 4: Mock boundary audit (mock_ocr only allowed when data == b"").
"""

from __future__ import annotations

import io
from pathlib import Path
from PIL import Image
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.media.ocr import InvoiceOCRService, parse_receipt_lines
from tests.conftest import TENANT_A_PERSONAL_HEADERS

REAL_RECEIPT_PATH = Path(
    r"C:/Users/ASUS TUF A17/.gemini/antigravity/brain/52e86402-cdc2-40b2-a277-9f17c02022f4/.user_uploaded/media_1796006951582_f01f5329.jpg"
)


def _make_scenic_image_bytes(color: tuple[int, int, int] = (45, 120, 200)) -> bytes:
    """Generate a clean image without text or QR metadata representing a landscape/object photo."""
    img = Image.new("RGB", (200, 200), color=color)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=90)
    return buf.getvalue()


# ==============================================================================
# Case 1: Real Invoice Extraction
# ==============================================================================
def test_case_1_real_receipt_ocr() -> None:
    """Verify real invoice extraction with Gemini Vision / PaddleOCR + DeepSeek."""
    if not REAL_RECEIPT_PATH.exists():
        pytest.skip(f"Real receipt image not found at {REAL_RECEIPT_PATH}")

    client = TestClient(app)
    img_bytes = REAL_RECEIPT_PATH.read_bytes()

    resp = client.post(
        "/api/v1/media/image",
        headers=TENANT_A_PERSONAL_HEADERS,
        files={"file": ("thanh_suong_bill.jpg", img_bytes, "image/jpeg")},
        data={"parse_qr": "false", "consent_recorded": "true"},
    )
    assert resp.status_code == 201, resp.text
    data = resp.json()

    assert data["image_category"] == "invoice"
    assert data["engine_mode"] in ("gemini_vision", "paddleocr_deepseek", "paddleocr")

    ocr = data.get("ocr", {})
    # Merchant name check: Must contain actual restaurant name, NOT mock
    merchant = (ocr.get("merchant_name") or "").upper()
    assert "THANH" in merchant or "SƯƠNG" in merchant or "HẢI SẢN" in merchant
    assert "TECHVN" not in merchant

    # Amount check: Total bill is 2.949.000 VND
    amount = ocr.get("amount_vnd")
    assert amount == 2_949_000
    assert amount != 1_230_000  # Must not be demo mock

    # Items check: Receipt has >10 line items (rau muống, mì xào, lẩu, soju...)
    items = ocr.get("items", [])
    assert len(items) >= 5
    for item in items:
        assert isinstance(item["name"], str) and len(item["name"]) > 0
        assert item.get("quantity", 0) > 0

    # Metadata fields: table & guests
    assert ocr.get("table_number") is not None
    assert ocr.get("guest_count") is not None or ocr.get("table_number") == "y16"


# ==============================================================================
# Case 2: Incomplete Invoice Handling (No Fake Mock Fallbacks)
# ==============================================================================
def test_case_2_incomplete_invoice_missing_merchant() -> None:
    """Verify that cropped invoices missing merchant or order_ref keep fields None, never mock."""
    # Test deterministic parsing with lines containing only amount and date (cropped bill)
    cropped_lines = [
        ("Tổng thanh toán: 350.000 đ", 0.95),
        ("Ngày lập: 29/11/2026", 0.90),
    ]

    res = parse_receipt_lines(
        cropped_lines,
        engine_mode="paddleocr",
    )

    # Amount should be extracted accurately
    assert res.amount_vnd == 350_000

    # Merchant name was NOT present, so it MUST remain None
    assert res.merchant_name is None
    assert res.merchant_name != "TechVN Gear Shop"
    assert res.merchant_name != "350.000 đ"
    assert res.merchant_name != "Tổng thanh toán: 350.000 đ"

    # Order ref was NOT present, so it MUST remain None
    assert res.order_ref is None
    assert res.order_ref != "ORD-DEMO-202611"

    # Date was present and should be extracted
    assert res.invoice_date == "29/11/2026"


def test_case_2_incomplete_invoice_only_amount_line() -> None:
    """Verify that a bill cropped to only a raw number line never falsely becomes merchant name."""
    raw_amount_lines = [
        ("780.000 VND", 0.92),
    ]
    res = parse_receipt_lines(raw_amount_lines, engine_mode="paddleocr")
    assert res.amount_vnd == 780_000
    assert res.merchant_name is None
    assert res.order_ref is None
    assert res.invoice_date is None


# ==============================================================================
# Case 3: General Image Recognition (Landscape / Object / Document)
# ==============================================================================
def test_case_3_general_image_recognition(client: TestClient) -> None:
    """Verify that photos of objects/landscapes without bills/QRs are classified as general_image."""
    scenic_bytes = _make_scenic_image_bytes(color=(30, 144, 255))

    resp = client.post(
        "/api/v1/media/image",
        headers=TENANT_A_PERSONAL_HEADERS,
        files={"file": ("landscape_ocean.jpg", scenic_bytes, "image/jpeg")},
        data={"parse_qr": "false", "consent_recorded": "true"},
    )
    assert resp.status_code == 201, resp.text
    data = resp.json()

    # Must be classified as general_image
    assert data["image_category"] == "general_image"
    assert data["requires_user_review"] is False

    # Financial fields must be null/empty
    ocr = data.get("ocr", {})
    assert ocr.get("amount_vnd") is None
    assert ocr.get("merchant_name") is None
    assert ocr.get("order_ref") is None
    assert ocr.get("items") == []

    # AI Description and Assessment must be provided
    assert data.get("ai_description") is not None
    assert len(data["ai_description"]) > 5
    assert data.get("ai_assessment") is not None
    assert len(data["ai_assessment"]) > 5


# ==============================================================================
# Case 4: Mock Boundary Audit (data == b"")
# ==============================================================================
def test_case_4_mock_only_triggers_on_empty_bytes() -> None:
    """Verify that mock fallback only triggers on data == b"" and never on real byte streams."""
    ocr_service = InvoiceOCRService()

    # 1. When data is empty bytes b"" -> synthetic mock allowed for offline unit tests
    empty_result = ocr_service.extract_invoice(b"", mime_type="image/png")
    assert empty_result.engine_mode == "mock_ocr"
    assert empty_result.merchant_name == "TechVN Gear Shop"
    assert empty_result.amount_vnd == 1_230_000

    # 2. When data is real image bytes of a blank or non-receipt image -> general_image, never mock!
    real_blank_bytes = _make_scenic_image_bytes(color=(100, 100, 100))
    real_result = ocr_service.extract_invoice(real_blank_bytes, mime_type="image/jpeg")
    assert real_result.engine_mode != "mock_ocr"
    assert real_result.merchant_name != "TechVN Gear Shop"
    assert real_result.amount_vnd is None
    assert real_result.items == []
