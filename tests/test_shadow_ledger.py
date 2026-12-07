from app.models.shadow_ledger import PendingTransaction
from tests.conftest import auth, register_and_login


async def test_log_transaction_against_unregistered_number_is_pending(client, seller_token):
    """Also the regression test for the `.delay()` crash: WhatsApp isn't
    configured in tests, so the invite is skipped and logged, never raised."""
    response = await client.post(
        "/api/v1/shadow-ledger/log",
        json={"counterparty_phone": "+919000000050", "counterparty_name": "Vijay", "amount": 120, "description": "Vegetables"},
        headers=auth(seller_token),
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "pending_invite"
    assert body["pending_transaction"]["status"] == "invited"
    assert body["invite_queued"] is False  # WhatsApp not configured: don't claim an invite was sent
    assert await PendingTransaction.find(PendingTransaction.counterparty_phone == "+919000000050").count() == 1


async def test_whatsapp_failure_never_breaks_logging(client, seller_token, monkeypatch):
    from app.core.config import settings
    import httpx

    monkeypatch.setattr(settings, "WHATSAPP_API_TOKEN", "x")
    monkeypatch.setattr(settings, "WHATSAPP_PHONE_NUMBER_ID", "123")

    import app.services.whatsapp_service as wa

    class FailingClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def post(self, *args, **kwargs):
            raise httpx.ConnectError("network down")

    monkeypatch.setattr(wa.httpx, "AsyncClient", FailingClient)
    response = await client.post(
        "/api/v1/shadow-ledger/log",
        json={"counterparty_phone": "+919000000055", "amount": 10},
        headers=auth(seller_token),
    )
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "pending_invite"
    assert response.json()["invite_queued"] is True  # configured: queued (delivery is best-effort)


async def test_log_transaction_against_already_registered_user_records_immediately(client, seller_token):
    buyer_token = await register_and_login(client, "+919000000051", "buyer")

    response = await client.post(
        "/api/v1/shadow-ledger/log",
        json={"counterparty_phone": "+919000000051", "counterparty_name": "Rahul", "amount": 75, "description": "Milk"},
        headers=auth(seller_token),
    )
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "recorded"
    assert body["pending_transaction"] is None

    expenses = await client.get("/api/v1/ledger/expenses", headers=auth(buyer_token))
    assert len(expenses.json()["items"]) == 1
    assert expenses.json()["items"][0]["amount"] == 75.0


async def test_bare_number_matches_registered_user(client, seller_token):
    """'9000000056' typed by the seller is the same person as the
    '+919000000056' who logged in."""
    await register_and_login(client, "+919000000056", "buyer")
    response = await client.post(
        "/api/v1/shadow-ledger/log",
        json={"counterparty_phone": "9000000056", "amount": 20},
        headers=auth(seller_token),
    )
    assert response.json()["status"] == "recorded"


async def test_invalid_amount_or_phone_rejected(client, seller_token):
    for body in (
        {"counterparty_phone": "+919000000057", "amount": 0},
        {"counterparty_phone": "+919000000057", "amount": -5},
        {"counterparty_phone": "not-a-phone", "amount": 5},
        {"counterparty_phone": "+919000000057", "amount": 5,
         "deduct_items": [{"product_id": "00000000-0000-0000-0000-000000000000", "quantity": 0}]},
    ):
        r = await client.post("/api/v1/shadow-ledger/log", json=body, headers=auth(seller_token))
        assert r.status_code == 422, body


async def test_deduct_items_reduce_stock_and_never_go_negative(client, seller_token, seller_shop):
    prod = (await client.post(
        f"/api/v1/catalog/shops/{seller_shop['id']}",
        json={"product_name": "Sugar", "price": 40, "stock_quantity": 3},
        headers=auth(seller_token),
    )).json()

    r = await client.post(
        "/api/v1/shadow-ledger/log",
        json={"counterparty_phone": "+919000000058", "amount": 200,
              "deduct_items": [{"product_id": prod["id"], "quantity": 5, "product_name": "Sugar"}]},
        headers=auth(seller_token),
    )
    assert r.status_code == 200, r.text

    catalog = (await client.get(f"/api/v1/catalog/shops/{seller_shop['id']}")).json()
    assert catalog["items"][0]["stock_quantity"] == 0
    assert catalog["items"][0]["status"] == "out_of_stock"


async def test_reconciliation_on_signup(client, seller_token):
    await client.post(
        "/api/v1/shadow-ledger/log",
        json={"counterparty_phone": "+919000000052", "counterparty_name": "New Person", "amount": 200, "description": "Groceries"},
        headers=auth(seller_token),
    )
    new_buyer_token = await register_and_login(client, "+919000000052", "buyer")
    expenses = await client.get("/api/v1/ledger/expenses", headers=auth(new_buyer_token))
    assert expenses.json()["total_amount"] == 200.0
