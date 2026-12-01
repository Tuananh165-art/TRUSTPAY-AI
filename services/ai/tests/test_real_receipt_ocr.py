import json
from fastapi.testclient import TestClient
from app.main import app
from tests.conftest import TENANT_A_PERSONAL_HEADERS

def test_real_receipt_upload():
    client = TestClient(app)
    img_path = r"C:/Users/ASUS TUF A17/.gemini/antigravity/brain/52e86402-cdc2-40b2-a277-9f17c02022f4/.user_uploaded/media_1796006951582_f01f5329.jpg"
    with open(img_path, "rb") as f:
        img_bytes = f.read()

    resp = client.post(
        "/api/v1/media/image",
        headers=TENANT_A_PERSONAL_HEADERS,
        files={"file": ("receipt.jpg", img_bytes, "image/jpeg")},
        data={"parse_qr": "false", "consent_recorded": "true"},
    )
    assert resp.status_code == 201, resp.text
    data = resp.json()
    assert data["engine_mode"] in ("paddleocr_deepseek", "gemini_vision")
    ocr = data.get("ocr", {})
    assert "THANH" in (ocr.get("merchant_name") or "").upper()
    assert ocr.get("amount_vnd") == 2949000
    assert len(ocr.get("items", [])) >= 10
    print("\nTEST PASSED: Real receipt OCR + DeepSeek returned:")
    print("Merchant:", ocr.get("merchant_name"))
    print("Phone:", ocr.get("merchant_phone"))
    print("Table:", ocr.get("table_number"))
    print("Guests:", ocr.get("guest_count"))
    print("Total:", ocr.get("amount_vnd"))
    print(f"Items count: {len(ocr.get('items', []))}")
    for it in ocr.get("items", []):
        print(f"  * {it['name']}: {it['quantity']} x {it.get('unit_price_vnd')} = {it.get('line_total_vnd')}")

if __name__ == "__main__":
    test_real_receipt_upload()
