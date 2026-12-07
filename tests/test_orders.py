import pytest
from unittest.mock import AsyncMock
from tests.conftest import auth, register_and_login, tiny_png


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


# --- Billing / payment idempotency ---

async def _bill(client, order, seller_token):
    item_id = order["items"][0]["id"]
    await client.patch(
        f"/api/v1/orders/{order['id']}/items/{item_id}",
        json={"status": "available", "unit_price": 25},
        headers=auth(seller_token),
    )
    return await client.post(f"/api/v1/orders/{order['id']}/send-invoice", headers=auth(seller_token))


async def test_double_send_invoice_is_rejected_and_stock_deducted_once(client, placed_order, seller_token):
    first = await _bill(client, placed_order, seller_token)
    second = await client.post(f"/api/v1/orders/{placed_order['id']}/send-invoice", headers=auth(seller_token))
    assert first.status_code == 200
    assert second.status_code == 400

    catalog = await client.get(f"/api/v1/catalog/shops/{placed_order['shop_id']}")
    assert catalog.json()["items"][0]["stock_quantity"] == 48

    from app.models.payment import Payment
    import uuid
    assert await Payment.find(Payment.order_id == uuid.UUID(placed_order["id"])).count() == 1


async def test_cannot_bill_with_no_available_items(client, placed_order, seller_token):
    r = await client.post(f"/api/v1/orders/{placed_order['id']}/send-invoice", headers=auth(seller_token))
    assert r.status_code == 400


async def test_double_cash_payment_is_rejected_and_income_recorded_once(client, placed_order, seller_token):
    await _bill(client, placed_order, seller_token)
    first = await client.post(f"/api/v1/payments/{placed_order['id']}/cash", headers=auth(seller_token))
    second = await client.post(f"/api/v1/payments/{placed_order['id']}/cash", headers=auth(seller_token))
    assert first.status_code == 200
    assert second.status_code == 400

    sales = await client.get("/api/v1/ledger/sales", headers=auth(seller_token))
    assert sales.json()["total_amount"] == 50.0
    assert len(sales.json()["items"]) == 1


async def test_items_cannot_change_after_billing(client, placed_order, seller_token):
    await _bill(client, placed_order, seller_token)
    item_id = placed_order["items"][0]["id"]
    r = await client.patch(
        f"/api/v1/orders/{placed_order['id']}/items/{item_id}",
        json={"status": "available", "unit_price": 1},
        headers=auth(seller_token),
    )
    assert r.status_code == 400


async def test_razorpay_webhook_rejects_bad_signature(client):
    r = await client.post("/api/v1/payments/webhook/razorpay", content=b'{"event":"payment.captured"}',
                          headers={"X-Razorpay-Signature": "nope"})
    assert r.status_code == 400


async def test_razorpay_webhook_marks_paid_once(client, placed_order, seller_token):
    import hashlib, hmac, json, uuid
    from app.models.payment import Payment

    await _bill(client, placed_order, seller_token)
    payment = await Payment.find_one(Payment.order_id == uuid.UUID(placed_order["id"]))
    payment.gateway_txn_id = "order_TEST123"
    await payment.save()

    body = json.dumps({"event": "payment.captured",
                       "payload": {"payment": {"entity": {"order_id": "order_TEST123"}}}}).encode()
    sig = hmac.new(b"test-webhook-secret", body, hashlib.sha256).hexdigest()
    for _ in range(2):  # Razorpay retries
        r = await client.post("/api/v1/payments/webhook/razorpay", content=body,
                              headers={"X-Razorpay-Signature": sig, "Content-Type": "application/json"})
        assert r.status_code == 200, r.text

    sales = await client.get("/api/v1/ledger/sales", headers=auth(seller_token))
    assert len(sales.json()["items"]) == 1


# --- Validation ---

async def test_order_validation(client, seller_shop, buyer_token):
    for body in (
        {"shop_id": seller_shop["id"], "items": []},
        {"shop_id": seller_shop["id"], "items": [{"requested_name": "Salt", "quantity": 0}]},
        {"shop_id": seller_shop["id"], "items": [{"requested_name": "Salt", "quantity": -2}]},
    ):
        r = await client.post("/api/v1/orders", json=body, headers=auth(buyer_token))
        assert r.status_code == 422, body


async def test_negative_price_or_stock_rejected(client, seller_shop, seller_token):
    for body in ({"product_name": "X", "price": -1}, {"product_name": "X", "price": 1, "stock_quantity": -1}):
        r = await client.post(f"/api/v1/catalog/shops/{seller_shop['id']}", json=body, headers=auth(seller_token))
        assert r.status_code == 422, body


async def test_catalog_search_is_literal_not_regex(client, seller_shop, seller_token, product):
    ok = await client.get(f"/api/v1/catalog/shops/{seller_shop['id']}", params={"q": "sal"})
    assert len(ok.json()["items"]) == 1
    regex = await client.get(f"/api/v1/catalog/shops/{seller_shop['id']}", params={"q": ".*"})
    assert regex.status_code == 200
    assert regex.json()["items"] == []


# --- Just-in-time cataloging ---

async def test_on_the_fly_resolves_item_in_own_shop(client, seller_shop, seller_token, buyer_token):
    order = (await client.post(
        "/api/v1/orders",
        json={"shop_id": seller_shop["id"], "source": "text", "items": [{"requested_name": "Maggi"}]},
        headers=auth(buyer_token),
    )).json()
    r = await client.post(
        f"/api/v1/catalog/shops/{seller_shop['id']}/on-the-fly",
        json={"product_name": "Maggi", "price": 14, "stock_quantity": 10, "order_item_id": order["items"][0]["id"]},
        headers=auth(seller_token),
    )
    assert r.status_code == 200, r.text
    updated = (await client.get(f"/api/v1/orders/{order['id']}", headers=auth(seller_token))).json()
    assert updated["items"][0]["status"] == "available"
    assert updated["items"][0]["product_id"] == r.json()["id"]


async def test_on_the_fly_cross_shop_is_blocked(client, seller_shop, buyer_token):
    """Seller B can't resolve (or attach products to) an item on seller A's order."""
    order = (await client.post(
        "/api/v1/orders",
        json={"shop_id": seller_shop["id"], "source": "text", "items": [{"requested_name": "Maggi"}]},
        headers=auth(buyer_token),
    )).json()

    other_token = await register_and_login(client, "+919000000097", "seller")
    other_shop = (await client.post("/api/v1/shops", json={"shop_name": "Other"}, headers=auth(other_token))).json()

    r = await client.post(
        f"/api/v1/catalog/shops/{other_shop['id']}/on-the-fly",
        json={"product_name": "Maggi", "price": 14, "order_item_id": order["items"][0]["id"]},
        headers=auth(other_token),
    )
    assert r.status_code == 404
    # ...and no orphan product was created first
    catalog = (await client.get(f"/api/v1/catalog/shops/{other_shop['id']}")).json()
    assert catalog["items"] == []


# --- Buyer order history / voice orders ---

async def test_buyer_lists_own_orders(client, placed_order, buyer_token):
    r = await client.get("/api/v1/orders/mine", headers=auth(buyer_token))
    assert r.status_code == 200, r.text
    assert [o["id"] for o in r.json()["items"]] == [placed_order["id"]]

    stranger = await register_and_login(client, "+919000000094", "buyer")
    r = await client.get("/api/v1/orders/mine", headers=auth(stranger))
    assert r.json()["items"] == []


async def test_voice_order_multipart(client, seller_shop, buyer_token, monkeypatch):
    import app.api.v1.orders as orders_router
    monkeypatch.setattr(orders_router, "transcribe_audio", AsyncMock(return_value="2 packet salt"))
    monkeypatch.setattr(orders_router, "parse_order_from_transcript",
                        AsyncMock(return_value=[{"requested_name": "salt", "quantity": 2}]))
    r = await client.post(
        "/api/v1/orders/voice",
        data={"shop_id": seller_shop["id"]},
        files={"audio": ("order.webm", b"fake-audio", "audio/webm")},
        headers=auth(buyer_token),
    )
    assert r.status_code == 200, r.text
    assert r.json()["source"] == "voice"
    assert r.json()["items"][0]["quantity"] == 2


async def test_voice_order_rejects_non_audio(client, seller_shop, buyer_token):
    r = await client.post(
        "/api/v1/orders/voice",
        data={"shop_id": seller_shop["id"]},
        files={"audio": ("x.html", b"<html>", "text/html")},
        headers=auth(buyer_token),
    )
    assert r.status_code == 415


async def test_dead_websocket_does_not_break_placing_order(client, seller_shop, product, buyer_token):
    import uuid
    from app.websockets.order_socket import manager

    class DeadSocket:
        async def send_json(self, payload):
            raise RuntimeError("socket closed")

    shop_id = uuid.UUID(seller_shop["id"])
    dead = DeadSocket()
    manager.active_connections.setdefault(shop_id, []).append(dead)
    try:
        r = await client.post(
            "/api/v1/orders",
            json={"shop_id": seller_shop["id"], "items": [{"requested_name": "Salt", "product_id": product["id"]}]},
            headers=auth(buyer_token),
        )
        assert r.status_code == 200, r.text
        assert dead not in manager.active_connections.get(shop_id, [])
        manager.disconnect(shop_id, dead)  # already gone: must not raise
    finally:
        manager.active_connections.pop(shop_id, None)


# --- Fallbacks ---

async def test_voice_log_with_no_amount_is_not_recorded(client, buyer_token, monkeypatch):
    import app.api.v1.fallbacks as fb
    monkeypatch.setattr(fb, "transcribe_audio", AsyncMock(return_value="bought some stuff"))
    monkeypatch.setattr(fb, "parse_voice_log", AsyncMock(return_value={
        "amount": 0.0, "category": "other", "description": "bought some stuff", "confidence": 0.0}))
    r = await client.post("/api/v1/fallbacks/voice-log", files={"audio": ("a.webm", b"x", "audio/webm")},
                          headers=auth(buyer_token))
    assert r.status_code == 422
    exp = await client.get("/api/v1/ledger/expenses", headers=auth(buyer_token))
    assert exp.json()["items"] == []


async def test_bill_ocr_rejects_non_image(client, buyer_token):
    r = await client.post("/api/v1/fallbacks/bill-ocr", files={"image": ("b.png", b"not an image", "image/png")},
                          headers=auth(buyer_token))
    assert r.status_code == 415


async def test_catalog_extract_without_ai_returns_502(client):
    r = await client.post("/api/v1/catalog/extract", files={"image": ("p.png", tiny_png(), "image/png")})
    assert r.status_code == 502


async def test_paid_order_appears_in_buyer_spending_once(client, placed_order, seller_token, buyer_token):
    await _bill(client, placed_order, seller_token)
    await client.post(f"/api/v1/payments/{placed_order['id']}/cash", headers=auth(seller_token))
    await client.post(f"/api/v1/payments/{placed_order['id']}/cash", headers=auth(seller_token))

    exp = (await client.get("/api/v1/ledger/expenses", headers=auth(buyer_token))).json()
    assert exp["total_amount"] == 50.0
    assert len(exp["items"]) == 1
    assert exp["items"][0]["source"] == "order"
    assert exp["items"][0]["counterparty_name"] == "Test Store"
