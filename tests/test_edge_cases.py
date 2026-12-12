"""Edge cases: concurrent actions on one order, payment retries, input
limits, and the cash-sale text matcher."""
import asyncio
import hashlib
import hmac
import uuid
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.core.config import settings
from app.core.exceptions import AppException
from app.models.catalog import Product
from app.models.ledger import LedgerEntry
from app.models.order import Order, OrderItemStatus, OrderStatus
from app.models.shadow_ledger import PendingTransaction, ShadowStatus
from app.models.shop import Shop
from tests.conftest import auth, register_and_login


@pytest.fixture
async def products(client, seller_shop, seller_token):
    out = []
    for name, price in (("Salt", 25), ("Sugar", 45)):
        r = await client.post(f"/api/v1/catalog/shops/{seller_shop['id']}",
                              json={"product_name": name, "price": price, "stock_quantity": 50},
                              headers=auth(seller_token))
        out.append(r.json())
    return out


@pytest.fixture
async def order(client, seller_shop, products, buyer_token):
    r = await client.post("/api/v1/orders", json={
        "shop_id": seller_shop["id"],
        "items": [{"requested_name": p["product_name"], "quantity": 2, "product_id": p["id"]} for p in products],
    }, headers=auth(buyer_token))
    assert r.status_code == 200, r.text
    return r.json()


async def _mark(client, order, idx, token, price=10):
    item_id = order["items"][idx]["id"]
    return await client.patch(f"/api/v1/orders/{order['id']}/items/{item_id}",
                              json={"status": "available", "unit_price": price}, headers=auth(token))


# --- Order lifecycle races ---

async def test_marking_two_items_at_once_keeps_both(client, order, seller_token):
    """Rapid taps on two items used to overwrite each other (whole-order save)."""
    a, b = await asyncio.gather(_mark(client, order, 0, seller_token, 25), _mark(client, order, 1, seller_token, 45))
    assert a.status_code == b.status_code == 200
    stored = await Order.find_one(Order.id == uuid.UUID(order["id"]))
    assert [i.status for i in stored.items] == [OrderItemStatus.AVAILABLE] * 2
    assert [i.unit_price for i in stored.items] == [25, 45]


async def test_stale_item_update_cannot_reopen_a_billed_order(client, order, seller_token):
    from app.services.order_service import mark_item_status
    await _mark(client, order, 0, seller_token)
    stale = await Order.find_one(Order.id == uuid.UUID(order["id"]))  # read before billing
    assert (await client.post(f"/api/v1/orders/{order['id']}/send-invoice", headers=auth(seller_token))).status_code == 200

    with pytest.raises(AppException) as exc:
        await mark_item_status(None, stale, stale.items[1].id, OrderItemStatus.AVAILABLE, 5, None)
    assert exc.value.status_code == 409
    stored = await Order.find_one(Order.id == stale.id)
    assert stored.status == OrderStatus.BILLED  # not flipped back to fulfilling


async def test_stale_cancel_cannot_cancel_a_billed_order(client, order, seller_token):
    from app.services.order_service import cancel_order
    await _mark(client, order, 0, seller_token)
    stale = await Order.find_one(Order.id == uuid.UUID(order["id"]))
    await client.post(f"/api/v1/orders/{order['id']}/send-invoice", headers=auth(seller_token))

    with pytest.raises(AppException):
        await cancel_order(stale)
    assert (await Order.find_one(Order.id == stale.id)).status == OrderStatus.BILLED


async def test_bill_includes_item_marked_just_before_billing(client, order, seller_token):
    from app.services.billing_service import finalize_bill_and_deduct_stock
    await _mark(client, order, 0, seller_token, 25)
    stale = await Order.find_one(Order.id == uuid.UUID(order["id"]))
    await _mark(client, order, 1, seller_token, 45)  # lands after the bill request read the order

    total = await finalize_bill_and_deduct_stock(None, stale)
    assert total == 2 * 25 + 2 * 45
    stored = await Order.find_one(Order.id == stale.id)
    assert stored.total_amount == 140 and stored.status == OrderStatus.BILLED


async def test_concurrent_bills_deduct_stock_once(client, order, seller_token, products):
    await _mark(client, order, 0, seller_token)
    r1, r2 = await asyncio.gather(
        client.post(f"/api/v1/orders/{order['id']}/send-invoice", headers=auth(seller_token)),
        client.post(f"/api/v1/orders/{order['id']}/send-invoice", headers=auth(seller_token)),
    )
    assert sorted([r1.status_code, r2.status_code])[0] == 200
    assert sorted([r1.status_code, r2.status_code])[1] in (400, 409)
    salt = await Product.find_one(Product.id == uuid.UUID(products[0]["id"]))
    assert salt.stock_quantity == 48


async def test_bill_total_has_no_float_drift(client, seller_shop, seller_token, buyer_token):
    r = await client.post("/api/v1/orders", json={"shop_id": seller_shop["id"], "items": [
        {"requested_name": "Biscuit", "quantity": 3}]}, headers=auth(buyer_token))
    o = r.json()
    await _mark(client, o, 0, seller_token, 19.99)
    bill = await client.post(f"/api/v1/orders/{o['id']}/send-invoice", headers=auth(seller_token))
    assert bill.json()["total_amount"] == 59.97


# --- Buyer cancellation ---

async def test_buyer_can_cancel_pending_order(client, order, buyer_token):
    r = await client.post(f"/api/v1/orders/{order['id']}/cancel", headers=auth(buyer_token))
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "cancelled"


async def test_buyer_cannot_cancel_once_shop_started(client, order, buyer_token, seller_token):
    await _mark(client, order, 0, seller_token)
    r = await client.post(f"/api/v1/orders/{order['id']}/cancel", headers=auth(buyer_token))
    assert r.status_code == 400
    assert "Ask them" in r.json()["detail"]


async def test_other_users_cannot_cancel(client, order):
    other_buyer = await register_and_login(client, "+919000000077", "buyer")
    other_seller = await register_and_login(client, "+919000000078", "seller")
    for token in (other_buyer, other_seller):
        r = await client.post(f"/api/v1/orders/{order['id']}/cancel", headers=auth(token))
        assert r.status_code == 404


# --- Online payment ---

@pytest.fixture
def razorpay(monkeypatch):
    import app.services.payment_service as ps
    monkeypatch.setattr(settings, "RAZORPAY_KEY_ID", "rzp_test_dummy")
    monkeypatch.setattr(settings, "RAZORPAY_KEY_SECRET", "secret123")
    fake = MagicMock()
    fake.order.create.side_effect = lambda payload: {"id": f"order_{uuid.uuid4().hex[:10]}", "amount": payload["amount"]}
    monkeypatch.setattr(ps, "_client", fake)
    return fake


async def _billed(client, order, seller_token, price=10):
    await _mark(client, order, 0, seller_token, price)
    r = await client.post(f"/api/v1/orders/{order['id']}/send-invoice", headers=auth(seller_token))
    assert r.status_code == 200, r.text


def _sign(order_id, payment_id, secret="secret123"):
    return hmac.new(secret.encode(), f"{order_id}|{payment_id}".encode(), hashlib.sha256).hexdigest()


async def test_retrying_online_payment_reuses_the_razorpay_order(client, order, seller_token, buyer_token, razorpay):
    await _billed(client, order, seller_token)
    first = await client.post(f"/api/v1/payments/{order['id']}/online", headers=auth(buyer_token))
    second = await client.post(f"/api/v1/payments/{order['id']}/online", headers=auth(buyer_token))
    assert first.status_code == second.status_code == 200
    assert first.json()["razorpay_order_id"] == second.json()["razorpay_order_id"]
    assert first.json()["amount"] == 2000  # 2 x Rs. 10, in paise
    assert razorpay.order.create.call_count == 1


async def test_bill_under_one_rupee_cannot_go_online(client, order, seller_token, buyer_token, razorpay):
    await _billed(client, order, seller_token, price=0.25)  # 2 x 0.25 = Rs. 0.50
    r = await client.post(f"/api/v1/payments/{order['id']}/online", headers=auth(buyer_token))
    assert r.status_code == 400
    assert "cash" in r.json()["detail"]


async def test_gateway_failure_is_a_clean_502(client, order, seller_token, buyer_token, razorpay):
    razorpay.order.create.side_effect = ConnectionError("down")
    await _billed(client, order, seller_token)
    r = await client.post(f"/api/v1/payments/{order['id']}/online", headers=auth(buyer_token))
    assert r.status_code == 502


async def test_checkout_confirm_marks_paid_once(client, order, seller_token, buyer_token, razorpay):
    await _billed(client, order, seller_token)
    rzp_order = (await client.post(f"/api/v1/payments/{order['id']}/online", headers=auth(buyer_token))).json()
    body = {"razorpay_order_id": rzp_order["razorpay_order_id"], "razorpay_payment_id": "pay_1",
            "razorpay_signature": _sign(rzp_order["razorpay_order_id"], "pay_1")}

    bad = await client.post(f"/api/v1/payments/{order['id']}/online/confirm",
                            json={**body, "razorpay_signature": "forged"}, headers=auth(buyer_token))
    assert bad.status_code == 400

    r1 = await client.post(f"/api/v1/payments/{order['id']}/online/confirm", json=body, headers=auth(buyer_token))
    r2 = await client.post(f"/api/v1/payments/{order['id']}/online/confirm", json=body, headers=auth(buyer_token))
    assert r1.status_code == r2.status_code == 200
    assert r1.json()["status"] == "paid"
    assert (await Order.find_one(Order.id == uuid.UUID(order["id"]))).status == OrderStatus.PAID
    assert await LedgerEntry.find(LedgerEntry.order_id == uuid.UUID(order["id"])).count() == 2  # 1 income + 1 expense


async def test_confirm_rejects_other_buyers_and_wrong_order(client, order, seller_token, buyer_token, razorpay):
    await _billed(client, order, seller_token)
    rzp_order = (await client.post(f"/api/v1/payments/{order['id']}/online", headers=auth(buyer_token))).json()
    other = await register_and_login(client, "+919000000079", "buyer")
    body = {"razorpay_order_id": rzp_order["razorpay_order_id"], "razorpay_payment_id": "pay_1",
            "razorpay_signature": _sign(rzp_order["razorpay_order_id"], "pay_1")}
    assert (await client.post(f"/api/v1/payments/{order['id']}/online/confirm", json=body,
                              headers=auth(other))).status_code == 404
    # A valid signature for a different Razorpay order doesn't pay this bill.
    wrong = {"razorpay_order_id": "order_other", "razorpay_payment_id": "pay_1",
             "razorpay_signature": _sign("order_other", "pay_1")}
    assert (await client.post(f"/api/v1/payments/{order['id']}/online/confirm", json=wrong,
                              headers=auth(buyer_token))).status_code == 404


# --- Input limits ---

async def test_blank_item_name_rejected(client, seller_shop, buyer_token):
    r = await client.post("/api/v1/orders", json={"shop_id": seller_shop["id"], "items": [
        {"requested_name": "   ", "quantity": 1}]}, headers=auth(buyer_token))
    assert r.status_code == 422


async def test_absurd_unit_price_rejected(client, order, seller_token):
    item_id = order["items"][0]["id"]
    r = await client.patch(f"/api/v1/orders/{order['id']}/items/{item_id}",
                           json={"status": "available", "unit_price": 1e12}, headers=auth(seller_token))
    assert r.status_code == 422


async def test_voice_order_with_nothing_recognised_is_explained(client, seller_shop, buyer_token, monkeypatch):
    import app.api.v1.orders as orders_router
    monkeypatch.setattr(orders_router, "transcribe_audio", AsyncMock(return_value="umm"))
    monkeypatch.setattr(orders_router, "parse_order_from_transcript", AsyncMock(return_value=[]))
    r = await client.post("/api/v1/orders/voice", data={"shop_id": seller_shop["id"]},
                          files={"audio": ("o.webm", b"x", "audio/webm")}, headers=auth(buyer_token))
    assert r.status_code == 422
    assert "couldn't make out" in r.json()["detail"]


async def test_negative_ledger_offset_is_not_a_server_error(client, buyer_token):
    r = await client.get("/api/v1/ledger/expenses?offset=-5", headers=auth(buyer_token))
    assert r.status_code == 200
    assert r.json()["total_amount"] == 0.0


async def test_ledger_total_covers_all_pages(client, buyer_token):
    for amount in (10.10, 20.20, 30.30):
        await client.post("/api/v1/ledger/manual", json={"type": "expense", "amount": amount},
                          headers=auth(buyer_token))
    r = await client.get("/api/v1/ledger/expenses?limit=1", headers=auth(buyer_token))
    assert len(r.json()["items"]) == 1
    assert r.json()["total_amount"] == 60.6


# --- Catalog ---

async def test_new_product_with_zero_stock_is_out_of_stock(client, seller_shop, seller_token):
    r = await client.post(f"/api/v1/catalog/shops/{seller_shop['id']}",
                          json={"product_name": "Ghee", "price": 500, "stock_quantity": 0}, headers=auth(seller_token))
    assert r.json()["status"] == "out_of_stock"


async def test_price_edit_keeps_concurrent_stock_deduction(client, products, seller_token, monkeypatch):
    """The edit used to save the whole product it had read, undoing a sale
    that deducted stock in between."""
    from app.services.inventory_service import deduct_stock
    import app.api.v1.catalog as catalog_router
    pid = uuid.UUID(products[0]["id"])
    real_find_one = Product.find_one

    class _SaleInBetween:
        """First lookup (the edit's read) triggers a sale right after it."""
        def __init__(self):
            self.done = False

        def __call__(self, *args, **kwargs):
            query = real_find_one(*args, **kwargs)
            if self.done:
                return query
            self.done = True

            async def run():
                found = await query
                await deduct_stock(pid, 5)
                return found
            return run()

    monkeypatch.setattr(catalog_router.Product, "find_one", _SaleInBetween())
    r = await client.patch(f"/api/v1/catalog/{pid}", json={"price": 30}, headers=auth(seller_token))
    assert r.status_code == 200, r.text
    stored = await Product.find_one(Product.id == pid)
    assert stored.price == 30 and stored.stock_quantity == 45


async def test_javascript_image_link_rejected(client, seller_shop, seller_token):
    r = await client.post(f"/api/v1/catalog/shops/{seller_shop['id']}",
                          json={"product_name": "X", "price": 1, "image_url": "javascript:alert(1)"},
                          headers=auth(seller_token))
    assert r.status_code == 422


# --- Shops ---

async def test_shop_name_cannot_be_blank_or_nulled(client, seller_shop, seller_token):
    blank = await client.patch(f"/api/v1/shops/{seller_shop['id']}", json={"shop_name": "   "},
                               headers=auth(seller_token))
    assert blank.status_code == 422
    nulled = await client.patch(f"/api/v1/shops/{seller_shop['id']}", json={"shop_name": None, "address": "New Rd"},
                                headers=auth(seller_token))
    assert nulled.status_code == 200, nulled.text
    assert nulled.json()["shop_name"] == "Test Store" and nulled.json()["address"] == "New Rd"


async def test_double_create_shop_leaves_one_shop(client):
    token = await register_and_login(client, "+919000000080", "seller")
    r1, r2 = await asyncio.gather(
        client.post("/api/v1/shops", json={"shop_name": "A"}, headers=auth(token)),
        client.post("/api/v1/shops", json={"shop_name": "A"}, headers=auth(token)),
    )
    assert sorted([r1.status_code, r2.status_code]) == [200, 400]
    me = await client.get("/api/v1/users/me", headers=auth(token))
    assert await Shop.find(Shop.owner_id == uuid.UUID(me.json()["id"])).count() == 1


# --- Cash-sale text matching ---

def _p(name, stock=10):
    return Product(shop_id=uuid.uuid4(), product_name=name, price=10, stock_quantity=stock)


def test_matcher_whole_words_only():
    from app.api.v1.shadow_ledger import match_products_in_text
    assert match_products_in_text("steam iron repair", [_p("tea")]) == []
    assert match_products_in_text("boil water", [_p("oil")]) == []


def test_matcher_ignores_prices_as_quantities():
    from app.api.v1.shadow_ledger import match_products_in_text
    for text in ("₹50 maggi", "rs 50 maggi", "Rs.50 maggi"):
        [m] = match_products_in_text(text, [_p("Maggi")])
        assert m["quantity"] == 1, text
    [m] = match_products_in_text("3 packets maggi", [_p("Maggi")])
    assert m["quantity"] == 3


def test_matcher_longer_name_wins():
    from app.api.v1.shadow_ledger import match_products_in_text
    got = match_products_in_text("2 milk powder", [_p("milk"), _p("milk powder")])
    assert [(m["product_name"], m["quantity"]) for m in got] == [("milk powder", 2)]


def test_matcher_caps_huge_quantities():
    from app.api.v1.shadow_ledger import match_products_in_text
    [m] = match_products_in_text("99999999 salt", [_p("salt")])
    assert m["quantity"] == 10_000


# --- Reconciliation ---

async def test_reconcile_twice_creates_one_entry(client):
    from app.workers.reconciliation_tasks import _reconcile
    seller = await register_and_login(client, "+919000000081", "seller")
    me = (await client.get("/api/v1/users/me", headers=auth(seller))).json()
    await PendingTransaction(initiator_user_id=uuid.UUID(me["id"]), counterparty_phone="+919000000082",
                             amount=99, status=ShadowStatus.INVITED).insert()
    new_user = uuid.uuid4()
    await asyncio.gather(_reconcile("+919000000082", new_user), _reconcile("+919000000082", new_user))
    entries = await LedgerEntry.find(LedgerEntry.user_id == new_user).to_list()
    assert len(entries) == 1
    assert entries[0].counterparty_phone == "+919000000081"


# --- Database outage ---

async def test_database_outage_is_a_clear_503(client, buyer_token, monkeypatch):
    """An unreachable database used to surface as an opaque 500 after a
    30 s hang; it's now a retryable 503 with a readable message."""
    from pymongo.errors import ServerSelectionTimeoutError
    from app.models.user import User as UserModel

    def unreachable(*args, **kwargs):
        raise ServerSelectionTimeoutError("localhost:27017: timed out")

    monkeypatch.setattr(UserModel, "find_one", unreachable)
    r = await client.get("/api/v1/users/me", headers=auth(buyer_token))
    assert r.status_code == 503
    assert "temporarily unavailable" in r.json()["detail"]
