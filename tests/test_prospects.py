import pytest
from unittest.mock import AsyncMock
from tests.conftest import register_and_login
import app.api.v1.prospects as prospects_router


async def test_banner_onboarding_and_conversion_flow(client, monkeypatch):
    # Mock NVIDIA NIM vision extraction and storage upload
    mock_extract = AsyncMock(return_value={
        "shop_name": "AI Supermarket",
        "address": "MG Road, Pune",
        "phone_number": "+919988776655",
        "gst_number": "27AABCU9603R1ZM",
        "confidence": 0.96
    })
    mock_upload = AsyncMock(return_value="http://localhost:8000/media/banners/test.jpg")
    
    monkeypatch.setattr(prospects_router, "extract_shop_banner", mock_extract)
    monkeypatch.setattr(prospects_router, "upload_banner_image", mock_upload)

    # 1. Field rep scans storefront banner photo
    response = await client.post(
        "/api/v1/prospects/scan-banner",
        files={"image": ("banner.jpg", b"fake_image_bytes", "image/jpeg")}
    )
    assert response.status_code == 200, response.text
    body = response.json()
    prospect_id = body["id"]
    assert body["shop_name"] == "AI Supermarket"
    assert body["address"] == "MG Road, Pune"
    assert body["phone_number"] == "+919988776655"
    assert body["status"] == "DRAFT"

    # 2. Field rep edits / verifies field values (Manual Verification Step)
    patch_resp = await client.patch(
        f"/api/v1/prospects/{prospect_id}",
        json={"shop_name": "AI Supermarket Verified", "phone_number": "+919988776655"}
    )
    assert patch_resp.status_code == 200
    assert patch_resp.json()["shop_name"] == "AI Supermarket Verified"

    # 3. Store owner consents -> register / login via OTP
    token = await register_and_login(client, "+919988776655", "seller")

    # 4. Convert prospect into active Shop during onboarding
    shop_resp = await client.post(
        "/api/v1/shops",
        json={
            "shop_name": "AI Supermarket Verified",
            "address": "MG Road, Pune",
            "category": "Grocery",
            "prospect_id": prospect_id
        },
        headers={"Authorization": f"Bearer {token}"},
    )
    assert shop_resp.status_code == 200, shop_resp.text
    shop = shop_resp.json()
    assert shop["shop_name"] == "AI Supermarket Verified"
    assert shop["gst_number"] == "27AABCU9603R1ZM"
    assert shop["banner_image_url"] == "http://localhost:8000/media/banners/test.jpg"

    # Verify prospect status transitioned to CONVERTED
    get_prospect = await client.get(f"/api/v1/prospects/{prospect_id}")
    assert get_prospect.status_code == 200
    assert get_prospect.json()["status"] == "CONVERTED"
