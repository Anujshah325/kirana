import pytest
from tests.conftest import register_and_login


@pytest.fixture
async def product(client, seller_shop, seller_token):
    response = await client.post(
        f"/api/v1/catalog/shops/{seller_shop['id']}",
        json={"product_name": "Salt", "price": 25, "stock_quantity": 50},
        headers={"Authorization": f"Bearer {seller_token}"},
    )
    return response.json()


@pytest.fixture
async def placed_order(client, seller_shop, product, buyer_token):
    response = await client.post(
        "/api/v1/orders",
        json={
            "shop_id": seller_shop["id"],
            "source": "catalog",
            "items": [{"requested_name": "Salt", "quantity": 2, "product_id": product["id"]}],
        },
        headers={"Authorization": f"Bearer {buyer_token}"},
    )
    return response.json()


async def test_place_order(placed_order):
    assert placed_order["status"] == "pending"
    assert len(placed_order["items"]) == 1
    assert placed_order["items"][0]["quantity"] == 2


async def test_bucket_system_mark_available(client, placed_order, seller_token):
    item_id = placed_order["items"][0]["id"]
    response = await client.patch(
        f"/api/v1/orders/{placed_order['id']}/items/{item_id}",
        json={"status": "available", "unit_price": 25},
        headers={"Authorization": f"Bearer {seller_token}"},
    )
    assert response.status_code == 200
    assert response.json()["status"] == "available"


async def test_full_order_lifecycle_bills_correctly_and_deducts_stock(client, placed_order, product, seller_token):
    item_id = placed_order["items"][0]["id"]
    await client.patch(
        f"/api/v1/orders/{placed_order['id']}/items/{item_id}",
        json={"status": "available", "unit_price": 25},
        headers={"Authorization": f"Bearer {seller_token}"},
    )

    invoice = await client.post(
        f"/api/v1/orders/{placed_order['id']}/send-invoice",
        headers={"Authorization": f"Bearer {seller_token}"},
    )
    assert invoice.status_code == 200
    assert invoice.json()["total_amount"] == 50.0  # 2 x 25

    catalog = await client.get(f"/api/v1/catalog/shops/{placed_order['shop_id']}")
    updated_product = catalog.json()["items"][0]
    assert updated_product["stock_quantity"] == 48  # 50 - 2, proves atomic deduction


async def test_cash_payment_records_income_and_marks_order_paid(client, placed_order, seller_token):
    """Regression test for a real bug found this session: neither the
    cash-payment path nor the order's own status ever reflected a
    completed sale, so Sales Track was always empty."""
    item_id = placed_order["items"][0]["id"]
    await client.patch(
        f"/api/v1/orders/{placed_order['id']}/items/{item_id}",
        json={"status": "available", "unit_price": 25},
        headers={"Authorization": f"Bearer {seller_token}"},
    )
    await client.post(f"/api/v1/orders/{placed_order['id']}/send-invoice", headers={"Authorization": f"Bearer {seller_token}"})

    cash_response = await client.post(
        f"/api/v1/payments/{placed_order['id']}/cash",
        headers={"Authorization": f"Bearer {seller_token}"},
    )
    assert cash_response.status_code == 200
    assert cash_response.json()["status"] == "paid"

    order_check = await client.get(f"/api/v1/orders/{placed_order['id']}", headers={"Authorization": f"Bearer {seller_token}"})
    assert order_check.json()["status"] == "paid"

    sales = await client.get("/api/v1/ledger/sales", headers={"Authorization": f"Bearer {seller_token}"})
    assert sales.json()["total_amount"] == 50.0
    assert len(sales.json()["items"]) == 1


async def test_cancel_pending_order(client, placed_order, seller_token):
    response = await client.post(
        f"/api/v1/orders/{placed_order['id']}/cancel",
        headers={"Authorization": f"Bearer {seller_token}"},
    )
    assert response.status_code == 200
    assert response.json()["status"] == "cancelled"


async def test_cannot_cancel_a_billed_order(client, placed_order, seller_token):
    item_id = placed_order["items"][0]["id"]
    await client.patch(
        f"/api/v1/orders/{placed_order['id']}/items/{item_id}",
        json={"status": "available", "unit_price": 25},
        headers={"Authorization": f"Bearer {seller_token}"},
    )
    await client.post(f"/api/v1/orders/{placed_order['id']}/send-invoice", headers={"Authorization": f"Bearer {seller_token}"})

    response = await client.post(
        f"/api/v1/orders/{placed_order['id']}/cancel",
        headers={"Authorization": f"Bearer {seller_token}"},
    )
    assert response.status_code == 400


# --- Multi-tenancy isolation ---

async def test_seller_cannot_see_another_sellers_orders(client, seller_shop, placed_order):
    other_seller_token = await register_and_login(client, "+919000000096", "seller")
    response = await client.get(
        f"/api/v1/orders/shops/{seller_shop['id']}",
        headers={"Authorization": f"Bearer {other_seller_token}"},
    )
    assert response.status_code == 404


async def test_get_order_requires_auth(client, placed_order):
    response = await client.get(f"/api/v1/orders/{placed_order['id']}")
    assert response.status_code in (401, 403)


async def test_stranger_cannot_view_someone_elses_order(client, placed_order):
    stranger_token = await register_and_login(client, "+919000000095", "buyer")
    response = await client.get(
        f"/api/v1/orders/{placed_order['id']}",
        headers={"Authorization": f"Bearer {stranger_token}"},
    )
    assert response.status_code == 404


async def test_buyer_can_view_their_own_order(client, placed_order, buyer_token):
    response = await client.get(
        f"/api/v1/orders/{placed_order['id']}",
        headers={"Authorization": f"Bearer {buyer_token}"},
    )
    assert response.status_code == 200
