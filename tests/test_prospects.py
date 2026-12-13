from unittest.mock import AsyncMock
from tests.conftest import auth, register_and_login, tiny_png
import app.api.v1.prospects as prospects_router


async def test_banner_onboarding_and_conversion_flow(client, monkeypatch):
    # Mock the Bedrock vision extraction and storage upload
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
        files={"image": ("banner.png", tiny_png(), "image/png")}
    )
    assert response.status_code == 200, response.text
    body = response.json()
    prospect_id = body["id"]
    assert body["shop_name"] == "AI Supermarket"
    assert body["status"] == "DRAFT"
    # The verified type is passed on, not the client's claim
    assert mock_extract.await_args.args[1] == "image/png"

    # 2. Field rep edits / verifies field values (Manual Verification Step)
    patch_resp = await client.patch(
        f"/api/v1/prospects/{prospect_id}",
        json={"shop_name": "AI Supermarket Verified", "phone_number": "+919988776655"}
    )
    assert patch_resp.status_code == 200
    assert patch_resp.json()["shop_name"] == "AI Supermarket Verified"

    # Draft product while in preview mode
    prod = await client.post(f"/api/v1/catalog/prospects/{prospect_id}",
                             json={"product_name": "Rice", "price": 60, "stock_quantity": 5})
    assert prod.status_code == 200, prod.text

    # 3. Store owner consents -> register / login via OTP
    token = await register_and_login(client, "+919988776655", "seller")

    # 4. Convert prospect into active Shop during onboarding
    shop_resp = await client.post(
        "/api/v1/shops",
        json={"shop_name": "AI Supermarket Verified", "address": "MG Road, Pune",
              "category": "Grocery", "prospect_id": prospect_id},
        headers=auth(token),
    )
    assert shop_resp.status_code == 200, shop_resp.text
    shop = shop_resp.json()
    assert shop["gst_number"] == "27AABCU9603R1ZM"
    assert shop["banner_image_url"] == "http://localhost:8000/media/banners/test.jpg"

    get_prospect = await client.get(f"/api/v1/prospects/{prospect_id}")
    assert get_prospect.json()["status"] == "CONVERTED"

    catalog = (await client.get(f"/api/v1/catalog/shops/{shop['id']}")).json()
    assert [p["product_name"] for p in catalog["items"]] == ["Rice"]

    # 5. A converted prospect is frozen and can't be claimed again
    assert (await client.patch(f"/api/v1/prospects/{prospect_id}", json={"shop_name": "x"})).status_code == 400
    assert (await client.post(f"/api/v1/catalog/prospects/{prospect_id}",
                              json={"product_name": "Dal", "price": 1})).status_code == 400
    other = await register_and_login(client, "+919988776600", "seller")
    again = await client.post("/api/v1/shops", json={"shop_name": "Mine now", "prospect_id": prospect_id},
                              headers=auth(other))
    assert again.status_code == 400


async def test_non_image_upload_is_rejected(client, monkeypatch):
    mock_extract = AsyncMock()
    monkeypatch.setattr(prospects_router, "extract_shop_banner", mock_extract)

    html = b"<html><script>alert(1)</script></html>"
    for name, ctype in (("evil.html", "text/html"), ("evil.jpg", "image/jpeg")):
        r = await client.post("/api/v1/prospects/scan-banner", files={"image": (name, html, ctype)})
        assert r.status_code == 415, r.text
    mock_extract.assert_not_awaited()


async def test_oversized_upload_is_rejected(client, monkeypatch):
    from app.core.config import settings
    monkeypatch.setattr(settings, "MAX_IMAGE_UPLOAD_MB", 0)
    r = await client.post("/api/v1/prospects/scan-banner", files={"image": ("b.png", tiny_png(), "image/png")})
    assert r.status_code == 413


async def test_ai_unavailable_returns_502(client):
    """No Bedrock key in tests: the vision call fails, and the API says so
    instead of inventing shop details."""
    r = await client.post("/api/v1/prospects/scan-banner", files={"image": ("b.png", tiny_png(), "image/png")})
    assert r.status_code == 502


async def test_prospect_status_cannot_be_set_to_converted(client):
    p = (await client.post("/api/v1/prospects", json={"shop_name": "Draft"})).json()
    r = await client.patch(f"/api/v1/prospects/{p['id']}", json={"status": "CONVERTED"})
    assert r.status_code == 422
    r = await client.patch(f"/api/v1/prospects/{p['id']}", json={"status": "PITCHED"})
    assert r.status_code == 200
