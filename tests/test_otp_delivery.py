"""OTP_DELIVERY="email" (the default, used while no SMS provider is set up):
every login must give an email, and nothing is created when it can't be sent."""
import pytest

from app.api.v1.auth import EMAIL_REQUIRED, NO_EMAIL_ON_FILE
from app.core.config import settings
from app.models.user import User
from tests.conftest import auth, clear_otp_cooldown, get_stored_otp

API = "/api/v1"
ADMIN_PHONE = "+919000000444"


@pytest.fixture(autouse=True)
def _email_only(monkeypatch):
    monkeypatch.setattr(settings, "OTP_DELIVERY", "email")
    monkeypatch.setattr(settings, "ADMIN_PHONES", ADMIN_PHONE)


def test_email_only_is_the_default():
    from app.core.config import Settings
    assert Settings.model_fields["OTP_DELIVERY"].default == "email"


@pytest.mark.parametrize("role, phone", [("buyer", "+919000000401"),
                                         ("seller", "+919000000402"),
                                         ("admin", ADMIN_PHONE)])
@pytest.mark.parametrize("email", [None, "", "   "])
async def test_every_role_needs_an_email_and_no_account_is_made(client, role, phone, email):
    body = {"phone_number": phone, "role": role}
    if email is not None:
        body["email"] = email
    r = await client.post(f"{API}/auth/otp/request", json=body)
    assert r.status_code == 422
    assert r.json()["detail"] == EMAIL_REQUIRED
    assert await User.find_one(User.phone_number == phone) is None
    assert await get_stored_otp(phone) is None


async def test_with_an_email_the_code_goes_by_email_and_login_works(client):
    phone = "+919000000403"
    r = await client.post(f"{API}/auth/otp/request",
                          json={"phone_number": phone, "role": "buyer", "email": "ravi@example.com"})
    assert r.status_code == 200
    assert r.json() == {"message": "OTP sent", "channel": "email", "destination": "ra***@example.com"}
    v = await client.post(f"{API}/auth/otp/verify", json={"phone_number": phone, "otp": await get_stored_otp(phone)})
    assert v.status_code == 200
    me = await client.get(f"{API}/users/me", headers=auth(v.json()["access_token"]))
    assert me.status_code == 200
    assert (await User.find_one(User.phone_number == phone)).email == "ravi@example.com"


async def test_admin_on_the_list_logs_in_with_an_email(client):
    r = await client.post(f"{API}/auth/otp/request",
                          json={"phone_number": ADMIN_PHONE, "role": "admin", "email": "boss@example.com"})
    assert r.status_code == 200 and r.json()["channel"] == "email"


async def test_admin_not_on_the_list_is_refused_before_the_email_check(client):
    r = await client.post(f"{API}/auth/otp/request", json={"phone_number": "+919000000405", "role": "admin"})
    assert r.status_code == 403


async def test_invalid_email_is_rejected(client):
    r = await client.post(f"{API}/auth/otp/request",
                          json={"phone_number": "+919000000406", "role": "buyer", "email": "not-an-email"})
    assert r.status_code == 422
    assert await User.find_one(User.phone_number == "+919000000406") is None


async def test_code_goes_to_the_email_on_file_not_the_typed_one(client):
    """Typing another address must not redirect someone else's login code."""
    phone = "+919000000407"
    await client.post(f"{API}/auth/otp/request",
                      json={"phone_number": phone, "role": "buyer", "email": "owner@example.com"})
    v = await client.post(f"{API}/auth/otp/verify", json={"phone_number": phone, "otp": await get_stored_otp(phone)})
    assert v.status_code == 200
    await clear_otp_cooldown(phone)
    r = await client.post(f"{API}/auth/otp/request",
                          json={"phone_number": phone, "role": "buyer", "email": "attacker@example.com"})
    assert r.status_code == 200
    assert r.json()["destination"] == "ow***@example.com"


async def test_verified_account_without_email_gets_a_clear_message(client):
    phone = "+919000000408"
    await User(phone_number=phone, role="buyer", is_verified=True).insert()
    r = await client.post(f"{API}/auth/otp/request",
                          json={"phone_number": phone, "role": "buyer", "email": "late@example.com"})
    assert r.status_code == 409
    assert r.json()["detail"] == NO_EMAIL_ON_FILE
    assert await get_stored_otp(phone) is None


async def test_failed_send_removes_the_new_empty_account(client, monkeypatch):
    async def fail(*args, **kwargs):
        return False
    monkeypatch.setattr("app.api.v1.auth.request_otp", fail)
    phone = "+919000000409"
    r = await client.post(f"{API}/auth/otp/request",
                          json={"phone_number": phone, "role": "buyer", "email": "x@example.com"})
    assert r.status_code == 502
    assert await User.find_one(User.phone_number == phone) is None


async def test_failed_send_keeps_an_existing_account(client, monkeypatch):
    phone = "+919000000410"
    await client.post(f"{API}/auth/otp/request",
                      json={"phone_number": phone, "role": "buyer", "email": "keep@example.com"})
    v = await client.post(f"{API}/auth/otp/verify", json={"phone_number": phone, "otp": await get_stored_otp(phone)})
    assert v.status_code == 200
    await clear_otp_cooldown(phone)

    async def fail(*args, **kwargs):
        return False
    monkeypatch.setattr("app.api.v1.auth.request_otp", fail)
    r = await client.post(f"{API}/auth/otp/request",
                          json={"phone_number": phone, "role": "buyer", "email": "keep@example.com"})
    assert r.status_code == 502
    assert await User.find_one(User.phone_number == phone) is not None
