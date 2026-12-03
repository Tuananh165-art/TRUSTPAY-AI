"""Receipt upload through FastAPI with fixture text and optional CPU OCR."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.media.ocr import InvoiceOCRService
from tests.conftest import TENANT_A_PERSONAL_HEADERS

_RECEIPT = Path(__file__).parents[3] / "data" / "fixtures" / "media" / "vi_receipt_999000.png"


@pytest.mark.parametrize(
    "engine", ["fixture", pytest.param("cpu", marks=pytest.mark.media_cpu)]
)
def test_receipt_upload(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, engine: str
) -> None:
    if engine == "fixture":
        monkeypatch.setattr(
            InvoiceOCRService,
            "_run_paddleocr",
            lambda *_: [
                ("Cửa hàng: TechShop VN", 0.99),
                ("Ngày: 28/11/2026", 0.99),
                ("Tổng cộng: 999.000 đ", 0.99),
            ],
        )

    response = client.post(
        "/api/v1/media/image",
        headers=TENANT_A_PERSONAL_HEADERS,
        files={"file": (_RECEIPT.name, _RECEIPT.read_bytes(), "image/png")},
        data={"parse_qr": "false", "consent_recorded": "true"},
    )
    assert response.status_code == 201
    body = response.json()
    assert body["engine_mode"] == "paddleocr"
    assert body["trust_class"] == "UNTRUSTED_USER_MEDIA"
    assert body["ocr"]["merchant_name"] == "TechShop VN"
    assert body["ocr"]["amount_vnd"] == 999_000
    assert body["ocr"]["invoice_date"] == "28/11/2026"
    assert body["ocr"]["requires_user_review"] is True
