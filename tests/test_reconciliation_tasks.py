from app.models.user import User
from tests.conftest import auth, get_stored_otp


async def test_reconciliation_populates_expense_track_on_signup(client, seller_token):
    """A transaction logged against an unregistered number retroactively
    appears once that person signs up (reconciliation runs as a
    BackgroundTask after OTP verification)."""
    r = await client.post(
        "/api/v1/shadow-ledger/log",
        json={"counterparty_phone": "+919000000053", "counterparty_name": "Someone", "amount": 300, "description": "Test purchase"},
        headers=auth(seller_token),
    )
    assert r.status_code == 200, r.text

    await client.post("/api/v1/auth/otp/request", json={"phone_number": "+919000000053", "role": "buyer"})
    assert await User.find_one(User.phone_number == "+919000000053") is not None

    otp = await get_stored_otp("+919000000053")
    verify_resp = await client.post("/api/v1/auth/otp/verify", json={"phone_number": "+919000000053", "otp": otp})
    new_buyer_token = verify_resp.json()["access_token"]

    expenses = await client.get("/api/v1/ledger/expenses", headers=auth(new_buyer_token))
    items = expenses.json()["items"]
    assert len(items) == 1
    assert items[0]["amount"] == 300.0
    assert items[0]["source"] == "shadow_ledger"


async def test_reconcile_is_idempotent(client, seller_token):
    from app.workers.reconciliation_tasks import _reconcile

    await client.post(
        "/api/v1/shadow-ledger/log",
        json={"counterparty_phone": "+919000000054", "amount": 50},
        headers=auth(seller_token),
    )
    await client.post("/api/v1/auth/otp/request", json={"phone_number": "+919000000054", "role": "buyer"})
    user = await User.find_one(User.phone_number == "+919000000054")
    await _reconcile("+919000000054", user.id)
    await _reconcile("+919000000054", user.id)

    from app.models.ledger import LedgerEntry
    assert await LedgerEntry.find(LedgerEntry.user_id == user.id).count() == 1
