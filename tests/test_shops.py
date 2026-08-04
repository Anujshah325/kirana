import pytest


async def test_create_shop(client, seller_token):
    response = await client.post(
        "/api/v1/shops",
        json={"shop_name": "Sharma Store", "address": "MG Road", "category": "grocery"},
        headers={"Authorization": f"Bearer {seller_token}"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["shop_name"] == "Sharma Store"
    assert body["qr_token"]  # a real signed token was generated


async def test_cannot_create_a_second_shop(client, seller_shop, seller_token):
    response = await client.post(
        "/api/v1/shops",
        json={"shop_name": "Second Shop Attempt"},
        headers={"Authorization": f"Bearer {seller_token}"},
    )
    assert response.status_code == 400


async def test_get_my_shop(client, seller_shop, seller_token):
    response = await client.get("/api/v1/shops/mine", headers={"Authorization": f"Bearer {seller_token}"})
    assert response.status_code == 200
    assert response.json()["id"] == seller_shop["id"]


async def test_seller_without_a_shop_gets_404_on_mine(client, seller_token):
    response = await client.get("/api/v1/shops/mine", headers={"Authorization": f"Bearer {seller_token}"})
    assert response.status_code == 404


async def test_shop_qr_scan_resolves_correctly(client, seller_shop):
    qr_response = await client.get(f"/api/v1/shops/{seller_shop['id']}/qr")
    assert qr_response.status_code == 200
    token = qr_response.json()["qr_token"]

    scan_response = await client.get(f"/api/v1/shops/by-qr/{token}")
    assert scan_response.status_code == 200
    assert scan_response.json()["id"] == seller_shop["id"]


async def test_edit_shop(client, seller_shop, seller_token):
    response = await client.patch(
        f"/api/v1/shops/{seller_shop['id']}",
        json={"address": "New Address"},
        headers={"Authorization": f"Bearer {seller_token}"},
    )
    assert response.status_code == 200
    assert response.json()["address"] == "New Address"


# --- Multi-tenancy isolation: the security fix from earlier this session ---

async def test_seller_cannot_edit_another_sellers_shop(client, seller_shop):
    from tests.conftest import register_and_login

    other_seller_token = await register_and_login(client, "+919000000099", "seller")
    response = await client.patch(
        f"/api/v1/shops/{seller_shop['id']}",
        json={"shop_name": "Hijacked"},
        headers={"Authorization": f"Bearer {other_seller_token}"},
    )
    assert response.status_code == 404  # not 403 — existence isn't confirmed to a non-owner
