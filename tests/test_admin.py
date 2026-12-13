"""Admin dashboard: who can get in, what it shows, and what its actions do."""
import pytest
import pytest_asyncio

from app.core.config import settings
from app.models.user import User
from tests.conftest import auth, register_and_login

ADMIN_PHONE = "+919000000099"
API = "/api/v1"


@pytest.fixture(autouse=True)
def _admin_list(monkeypatch):
    monkeypatch.setattr(settings, "ADMIN_PHONES", f"{ADMIN_PHONE}, 9000000098")


@pytest_asyncio.fixture
async def admin_token(client):
    return await register_and_login(client, ADMIN_PHONE, "admin")


@pytest_asyncio.fixture
async def paid_order(client, seller_shop, seller_token, buyer_token):
    """One paid ₹50 order, one pending order."""
    p = await client.post(f"{API}/catalog/shops/{seller_shop['id']}", headers=auth(seller_token),
                          json={"product_name": "Rice", "price": 50, "stock_quantity": 10})
    product = p.json()
    o = await client.post(f"{API}/orders", headers=auth(buyer_token), json={
        "shop_id": seller_shop["id"], "items": [{"requested_name": "Rice", "quantity": 1, "product_id": product["id"]}]})
    order = o.json()
    await client.patch(f"{API}/orders/{order['id']}/items/{order['items'][0]['id']}", headers=auth(seller_token),
                       json={"status": "available", "unit_price": 50})
    r = await client.post(f"{API}/orders/{order['id']}/send-invoice", headers=auth(seller_token))
    assert r.status_code == 200, r.text
    r = await client.post(f"{API}/payments/{order['id']}/cash", headers=auth(seller_token))
    assert r.status_code == 200, r.text
    pending = (await client.post(f"{API}/orders", headers=auth(buyer_token), json={
        "shop_id": seller_shop["id"], "items": [{"requested_name": "Dal", "quantity": 2}]})).json()
    return {"paid": order, "pending": pending, "product": product}


# ---------- access ----------

async def test_unlisted_number_cannot_start_admin_login(client):
    r = await client.post(f"{API}/auth/otp/request", json={"phone_number": "+919000000077", "role": "admin"})
    assert r.status_code == 403
    assert "admin access" in r.json()["detail"]
    assert await User.find_one(User.phone_number == "+919000000077") is None  # nothing created


async def test_listed_number_gets_in_including_bare_10_digit_form(client):
    token = await register_and_login(client, "+919000000098", "admin")  # listed as "9000000098"
    r = await client.get(f"{API}/admin/overview", headers=auth(token))
    assert r.status_code == 200, r.text


async def test_customers_and_shop_owners_are_refused(client, buyer_token, seller_token):
    for token in (buyer_token, seller_token):
        for path in ("/admin/overview", "/admin/shops", "/admin/users", "/admin/orders"):
            r = await client.get(f"{API}{path}", headers=auth(token))
            assert r.status_code == 403, (path, r.status_code)
    assert (await client.get(f"{API}/admin/overview")).status_code in (401, 403)


async def test_removing_number_from_list_revokes_access_at_once(client, admin_token, monkeypatch):
    assert (await client.get(f"{API}/admin/overview", headers=auth(admin_token))).status_code == 200
    monkeypatch.setattr(settings, "ADMIN_PHONES", "")
    assert (await client.get(f"{API}/admin/overview", headers=auth(admin_token))).status_code == 403


async def test_existing_customer_number_cannot_become_admin(client, monkeypatch):
    await register_and_login(client, "+919000000055", "buyer")
    monkeypatch.setattr(settings, "ADMIN_PHONES", "+919000000055")
    r = await client.post(f"{API}/auth/otp/request", json={"phone_number": "+919000000055", "role": "admin"})
    assert r.status_code == 409
    assert "registered as a buyer" in r.json()["detail"]


async def test_admin_number_on_customer_login_gets_clear_message(client, admin_token):
    r = await client.post(f"{API}/auth/otp/request", json={"phone_number": ADMIN_PHONE, "role": "buyer"})
    assert r.status_code == 409
    assert "registered as an admin" in r.json()["detail"]


# ---------- overview / lists ----------

async def test_overview_counts_and_sales(client, admin_token, paid_order):
    r = await client.get(f"{API}/admin/overview", headers=auth(admin_token))
    data = r.json()
    assert data["customers"] == 1 and data["shop_owners"] == 1 and data["shops"] == 1
    assert data["orders"] == 2
    assert data["orders_by_status"]["paid"] == 1 and data["orders_by_status"]["pending"] == 1
    assert data["sales_all_time"] == 50 and data["sales_today"] == 50 and data["sales_30d"] == 50
    assert len(data["recent_orders"]) == 2 and data["recent_orders"][0]["shop_name"] == "Test Store"


async def test_shop_list_has_owner_and_stats_and_search(client, admin_token, paid_order):
    r = await client.get(f"{API}/admin/shops", headers=auth(admin_token))
    row = r.json()["items"][0]
    assert row["owner"]["phone_number"] == "+919000000010"
    assert (row["product_count"], row["order_count"], row["open_orders"], row["sales_total"]) == (1, 2, 1, 50)
    for q in ("test sto", "9000000010", "Test Road"):
        r = await client.get(f"{API}/admin/shops", params={"q": q}, headers=auth(admin_token))
        assert r.json()["total"] == 1, q
    r = await client.get(f"{API}/admin/shops", params={"q": "nomatch"}, headers=auth(admin_token))
    assert r.json()["total"] == 0


async def test_search_text_with_regex_characters_is_safe(client, admin_token, paid_order):
    for path in ("shops", "users", "orders"):
        r = await client.get(f"{API}/admin/{path}", params={"q": "(+91[*"}, headers=auth(admin_token))
        assert r.status_code == 200, (path, r.text)


async def test_user_list_shows_customer_spend_and_owner_shop(client, admin_token, paid_order):
    r = await client.get(f"{API}/admin/users", params={"role": "buyer"}, headers=auth(admin_token))
    buyer = r.json()["items"][0]
    assert buyer["order_count"] == 2 and buyer["spent"] == 50
    r = await client.get(f"{API}/admin/users", params={"role": "seller"}, headers=auth(admin_token))
    assert r.json()["items"][0]["shop"]["shop_name"] == "Test Store"


async def test_order_list_filters(client, admin_token, paid_order, seller_shop):
    h = auth(admin_token)
    assert (await client.get(f"{API}/admin/orders", headers=h)).json()["total"] == 2
    assert (await client.get(f"{API}/admin/orders", params={"status": "paid"}, headers=h)).json()["total"] == 1
    assert (await client.get(f"{API}/admin/orders", params={"shop_id": seller_shop["id"]}, headers=h)).json()["total"] == 2
    assert (await client.get(f"{API}/admin/orders", params={"q": "9000000011"}, headers=h)).json()["total"] == 2
    detail = (await client.get(f"{API}/admin/orders/{paid_order['paid']['id']}", headers=h)).json()
    assert detail["shop_name"] == "Test Store" and detail["total_amount"] == 50 and len(detail["items"]) == 1
    assert detail["shop_owner_phone"] == "+919000000010"


async def test_paging_is_clamped(client, admin_token, paid_order):
    r = await client.get(f"{API}/admin/orders", params={"limit": 1, "offset": -5}, headers=auth(admin_token))
    assert r.status_code == 200 and len(r.json()["items"]) == 1 and r.json()["has_more"] is True


# ---------- actions ----------

async def test_paused_shop_refuses_new_orders_until_resumed(client, admin_token, seller_shop, buyer_token):
    h = auth(admin_token)
    r = await client.patch(f"{API}/admin/shops/{seller_shop['id']}", json={"is_active": False}, headers=h)
    assert r.status_code == 200 and r.json()["is_active"] is False
    shop = (await client.get(f"{API}/shops/by-qr/{seller_shop['qr_token']}")).json()
    assert shop["is_active"] is False
    order = {"shop_id": seller_shop["id"], "items": [{"requested_name": "Milk", "quantity": 1}]}
    r = await client.post(f"{API}/orders", json=order, headers=auth(buyer_token))
    assert r.status_code == 403 and "isn't taking orders" in r.json()["detail"]
    assert (await client.get(f"{API}/admin/shops", params={"status": "paused"}, headers=h)).json()["total"] == 1
    await client.patch(f"{API}/admin/shops/{seller_shop['id']}", json={"is_active": True}, headers=h)
    assert (await client.post(f"{API}/orders", json=order, headers=auth(buyer_token))).status_code == 200


async def test_blocked_user_is_logged_out_and_cannot_log_back_in(client, admin_token, buyer_token):
    buyer = await User.find_one(User.phone_number == "+919000000011")
    h = auth(admin_token)
    r = await client.patch(f"{API}/admin/users/{buyer.id}", json={"is_blocked": True}, headers=h)
    assert r.status_code == 200 and r.json()["is_blocked"] is True
    r = await client.get(f"{API}/users/me", headers=auth(buyer_token))
    assert r.status_code == 401 and "blocked" in r.json()["detail"]
    r = await client.post(f"{API}/auth/otp/request", json={"phone_number": "+919000000011", "role": "buyer"})
    assert r.status_code == 403 and "blocked" in r.json()["detail"]
    await client.patch(f"{API}/admin/users/{buyer.id}", json={"is_blocked": False}, headers=h)
    assert (await client.get(f"{API}/users/me", headers=auth(buyer_token))).status_code == 200


async def test_admins_cannot_be_blocked(client, admin_token):
    admin = await User.find_one(User.phone_number == ADMIN_PHONE)
    r = await client.patch(f"{API}/admin/users/{admin.id}", json={"is_blocked": True}, headers=auth(admin_token))
    assert r.status_code == 400


async def test_admin_cancels_stuck_order_but_not_a_paid_one(client, admin_token, paid_order):
    h = auth(admin_token)
    r = await client.post(f"{API}/admin/orders/{paid_order['pending']['id']}/cancel", headers=h)
    assert r.status_code == 200 and r.json()["status"] == "cancelled"
    r = await client.post(f"{API}/admin/orders/{paid_order['paid']['id']}/cancel", headers=h)
    assert r.status_code == 400


async def test_unknown_ids_are_404(client, admin_token):
    h = auth(admin_token)
    missing = "00000000-0000-0000-0000-000000000000"
    for method, path in (("get", f"/admin/shops/{missing}"), ("get", f"/admin/orders/{missing}"),
                         ("post", f"/admin/orders/{missing}/cancel")):
        r = await getattr(client, method)(f"{API}{path}", headers=h)
        assert r.status_code == 404, path
    r = await client.patch(f"{API}/admin/users/{missing}", json={"is_blocked": True}, headers=h)
    assert r.status_code == 404
