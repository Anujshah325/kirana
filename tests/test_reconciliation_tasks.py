import pytest
from sqlalchemy import select
from app.models.user import User


async def test_reconciliation_populates_expense_track_on_signup(client, seller_token, db_session, monkeypatch):
    """Directly exercises the reconciliation logic that normally runs
    via a Celery worker (not running in this test environment) —
    proves the actual Shadow Ledger payoff: a transaction logged
    against an unregistered number retroactively appears once that
    person signs up."""
    import app.workers.reconciliation_tasks as reconciliation_module
    from tests.conftest import TestSessionLocal

    # The task module hardcodes AsyncSessionLocal from the app's real
    # settings.DATABASE_URL, bypassing the get_db override the test
    # client uses — patch it to the test database for this test only.
    monkeypatch.setattr(reconciliation_module, "AsyncSessionLocal", TestSessionLocal)

    await client.post(
        "/api/v1/shadow-ledger/log",
        json={"counterparty_phone": "+919000000053", "counterparty_name": "Someone", "amount": 300, "description": "Test purchase"},
        headers={"Authorization": f"Bearer {seller_token}"},
    )

    await client.post("/api/v1/auth/otp/request", json={"phone_number": "+919000000053", "role": "buyer"})
    result = await db_session.execute(select(User).where(User.phone_number == "+919000000053"))
    new_user = result.scalar_one()

    from app.workers.reconciliation_tasks import _reconcile
    await _reconcile("+919000000053", new_user.id)

    import redis.asyncio as redis
    from app.core.config import settings
    r = redis.from_url(settings.REDIS_URL, decode_responses=True)
    otp = await r.get("otp:+919000000053")
    verify_resp = await client.post("/api/v1/auth/otp/verify", json={"phone_number": "+919000000053", "otp": otp})
    new_buyer_token = verify_resp.json()["access_token"]

    expenses = await client.get("/api/v1/ledger/expenses", headers={"Authorization": f"Bearer {new_buyer_token}"})
    items = expenses.json()["items"]
    assert len(items) == 1
    assert items[0]["amount"] == 300.0
    assert items[0]["source"] == "shadow_ledger"
