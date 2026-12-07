from app.core.config import settings
from app.models.user import User
from tests.conftest import clear_otp_cooldown, auth, get_stored_otp, register_and_login


async def test_otp_request_creates_unverified_user(client):
    response = await client.post("/api/v1/auth/otp/request", json={"phone_number": "+919000000001", "role": "seller"})
    assert response.status_code == 200

    user = await User.find_one(User.phone_number == "+919000000001")
    assert user is not None
    assert user.role.value == "seller"
    assert user.is_verified is False


async def test_otp_verify_with_wrong_code_fails(client):
    await client.post("/api/v1/auth/otp/request", json={"phone_number": "+919000000002", "role": "buyer"})
    otp = await get_stored_otp("+919000000002")
    wrong = "000000" if otp != "000000" else "111111"
    response = await client.post("/api/v1/auth/otp/verify", json={"phone_number": "+919000000002", "otp": wrong})
    assert response.status_code == 400


async def test_otp_verify_with_correct_code_succeeds_and_returns_token(client):
    await client.post("/api/v1/auth/otp/request", json={"phone_number": "+919000000003", "role": "buyer"})
    otp = await get_stored_otp("+919000000003")

    response = await client.post("/api/v1/auth/otp/verify", json={"phone_number": "+919000000003", "otp": otp})
    assert response.status_code == 200
    body = response.json()
    assert "access_token" in body
    assert body["token_type"] == "bearer"


async def test_otp_is_single_use(client):
    await client.post("/api/v1/auth/otp/request", json={"phone_number": "+919000000004", "role": "buyer"})
    otp = await get_stored_otp("+919000000004")
    first = await client.post("/api/v1/auth/otp/verify", json={"phone_number": "+919000000004", "otp": otp})
    second = await client.post("/api/v1/auth/otp/verify", json={"phone_number": "+919000000004", "otp": otp})
    assert first.status_code == 200
    assert second.status_code == 400


async def test_otp_attempt_limit_burns_the_code(client):
    phone = "+919000000005"
    await client.post("/api/v1/auth/otp/request", json={"phone_number": phone, "role": "buyer"})
    otp = await get_stored_otp(phone)
    wrong = "000000" if otp != "000000" else "111111"

    for _ in range(settings.OTP_MAX_ATTEMPTS):
        r = await client.post("/api/v1/auth/otp/verify", json={"phone_number": phone, "otp": wrong})
        assert r.status_code == 400

    # Even the right code no longer works: brute force is cut off.
    r = await client.post("/api/v1/auth/otp/verify", json={"phone_number": phone, "otp": otp})
    assert r.status_code == 400
    assert await get_stored_otp(phone) is None


async def test_otp_resend_cooldown_returns_429(client):
    phone = "+919000000006"
    first = await client.post("/api/v1/auth/otp/request", json={"phone_number": phone, "role": "buyer"})
    second = await client.post("/api/v1/auth/otp/request", json={"phone_number": phone, "role": "buyer"})
    assert first.status_code == 200
    assert second.status_code == 429


async def test_otp_request_cannot_take_over_existing_email(client):
    """An unauthenticated caller must not be able to point someone else's
    login code at their own inbox."""
    phone = "+919000000007"
    await client.post("/api/v1/auth/otp/request",
                      json={"phone_number": phone, "role": "buyer", "email": "owner@example.com"})
    otp = await get_stored_otp(phone)
    await client.post("/api/v1/auth/otp/verify", json={"phone_number": phone, "otp": otp})

    await clear_otp_cooldown(phone)
    await client.post("/api/v1/auth/otp/request",
                      json={"phone_number": phone, "role": "buyer", "email": "attacker@example.com"})

    user = await User.find_one(User.phone_number == phone)
    assert user.email == "owner@example.com"


async def test_invalid_phone_is_rejected(client):
    response = await client.post("/api/v1/auth/otp/request", json={"phone_number": "12ab", "role": "buyer"})
    assert response.status_code == 422


async def test_protected_endpoint_rejects_missing_token(client):
    response = await client.get("/api/v1/users/me")
    assert response.status_code in (401, 403)  # FastAPI's default missing-header behavior can be either


async def test_protected_endpoint_accepts_valid_token(client, seller_token):
    response = await client.get("/api/v1/users/me", headers=auth(seller_token))
    assert response.status_code == 200
    assert response.json()["role"] == "seller"


async def test_bare_ten_digit_number_is_normalised_to_plus91(client):
    token = await register_and_login(client, "9000000008", "buyer")
    me = await client.get("/api/v1/users/me", headers=auth(token))
    assert me.json()["phone_number"] == "+919000000008"


async def test_otp_request_reports_masked_destination(client):
    r = await client.post("/api/v1/auth/otp/request",
                          json={"phone_number": "+919000000009", "role": "buyer", "email": "someone@example.com"})
    assert r.json()["channel"] == "email"
    assert r.json()["destination"] == "so***@example.com"

    r = await client.post("/api/v1/auth/otp/request", json={"phone_number": "+919000000019", "role": "buyer"})
    assert r.json() == {"message": "OTP sent", "channel": "sms", "destination": "******0019"}


async def test_verified_account_cannot_sign_in_with_other_role(client, seller_token):
    r = await client.post("/api/v1/auth/otp/request", json={"phone_number": "+919000000010", "role": "buyer"})
    assert r.status_code == 409
    assert "seller" in r.json()["detail"]
    user = await User.find_one(User.phone_number == "+919000000010")
    assert user.role.value == "seller"


async def test_unverified_stub_takes_the_new_role(client):
    phone = "+919000000020"
    await client.post("/api/v1/auth/otp/request", json={"phone_number": phone, "role": "seller"})
    await clear_otp_cooldown(phone)
    r = await client.post("/api/v1/auth/otp/request", json={"phone_number": phone, "role": "buyer"})
    assert r.status_code == 200
    token = (await client.post("/api/v1/auth/otp/verify",
                               json={"phone_number": phone, "otp": await get_stored_otp(phone)})).json()["access_token"]
    me = await client.get("/api/v1/users/me", headers=auth(token))
    assert me.json()["role"] == "buyer"
