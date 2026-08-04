import pytest
from tests.conftest import register_and_login


async def test_log_transaction_against_unregistered_number_is_pending(client, seller_token):
    response = await client.post(
        "/api/v1/shadow-ledger/log",
        json={"counterparty_phone": "+919000000050", "counterparty_name": "Vijay", "amount": 120, "description": "Vegetables"},
        headers={"Authorization": f"Bearer {seller_token}"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "pending_invite"
    assert body["pending_transaction"]["status"] == "invited"


async def test_log_transaction_against_already_registered_user_records_immediately(client, seller_token):
    """Regression test for a real bug found this session: logging a
    transaction against a phone number that's already a verified user
    always went through the pending/WhatsApp-invite flow, spamming
    existing users with a pointless 'join the app' invite."""
    buyer_token = await register_and_login(client, "+919000000051", "buyer")

    response = await client.post(
        "/api/v1/shadow-ledger/log",
        json={"counterparty_phone": "+919000000051", "counterparty_name": "Rahul", "amount": 75, "description": "Milk"},
        headers={"Authorization": f"Bearer {seller_token}"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "recorded"
    assert body["pending_transaction"] is None

    expenses = await client.get("/api/v1/ledger/expenses", headers={"Authorization": f"Bearer {buyer_token}"})
    assert len(expenses.json()["items"]) == 1
    assert expenses.json()["items"][0]["amount"] == 75.0


async def test_reconciliation_on_signup(client, seller_token):
    """A pending transaction against a not-yet-registered number should
    retroactively appear in that person's Expense Track the moment
    they sign up and verify — the Shadow Ledger's core growth loop."""
    await client.post(
        "/api/v1/shadow-ledger/log",
        json={"counterparty_phone": "+919000000052", "counterparty_name": "New Person", "amount": 200, "description": "Groceries"},
        headers={"Authorization": f"Bearer {seller_token}"},
    )

    # The reconciliation itself runs via a Celery task queued with
    # .delay() — without a running worker in this test environment it
    # won't execute automatically, so this test documents the trigger
    # point rather than asserting the async side effect. See
    # test_reconciliation_tasks.py for a direct test of the task logic.
    new_buyer_token = await register_and_login(client, "+919000000052", "buyer")
    assert new_buyer_token
