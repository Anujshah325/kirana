import pytest


async def test_otp_request_creates_unverified_user(client, db_session):
    from sqlalchemy import select
    from app.models.user import User

    response = await client.post("/api/v1/auth/otp/request", json={"phone_number": "+919000000001", "role": "seller"})
    assert response.status_code == 200

    result = await db_session.execute(select(User).where(User.phone_number == "+919000000001"))
    user = result.scalar_one()
    assert user.role.value == "seller"
    assert user.is_verified is False


async def test_otp_verify_with_wrong_code_fails(client):
    await client.post("/api/v1/auth/otp/request", json={"phone_number": "+919000000002", "role": "buyer"})
    response = await client.post("/api/v1/auth/otp/verify", json={"phone_number": "+919000000002", "otp": "000000"})
    assert response.status_code == 400


async def test_otp_verify_with_correct_code_succeeds_and_returns_token(client):
    import redis.asyncio as redis
    from app.core.config import settings

    await client.post("/api/v1/auth/otp/request", json={"phone_number": "+919000000003", "role": "buyer"})
    r = redis.from_url(settings.REDIS_URL, decode_responses=True)
    otp = await r.get("otp:+919000000003")

    response = await client.post("/api/v1/auth/otp/verify", json={"phone_number": "+919000000003", "otp": otp})
    assert response.status_code == 200
    body = response.json()
    assert "access_token" in body
    assert body["token_type"] == "bearer"


async def test_protected_endpoint_rejects_missing_token(client):
    response = await client.get("/api/v1/users/me")
    assert response.status_code in (401, 403)  # FastAPI's default missing-header behavior can be either


async def test_protected_endpoint_accepts_valid_token(client, seller_token):
    response = await client.get("/api/v1/users/me", headers={"Authorization": f"Bearer {seller_token}"})
    assert response.status_code == 200
    assert response.json()["role"] == "seller"
