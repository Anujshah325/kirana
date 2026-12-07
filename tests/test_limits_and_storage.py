"""Login codes stored in MongoDB, rate limits, and one account per phone number."""
from datetime import timedelta

import pytest
from mongomock_motor import AsyncMongoMockClient
from pymongo.errors import DuplicateKeyError
from starlette.requests import Request

from app.core import kv_store
from app.core.config import settings
from app.core.database import _prepare_unique_phone_index
from app.core.rate_limit import client_ip
from app.models.kv import KVEntry
from app.models.user import User, UserRole
from app.services.auth_service import verify_otp
from app.utils.time import utcnow
from tests.conftest import clear_otp_cooldown, auth, get_stored_otp, register_and_login


async def _request_code(client, phone, role="buyer"):
    return await client.post("/api/v1/auth/otp/request", json={"phone_number": phone, "role": role})


# ---------- login codes live in the database ----------

async def test_login_code_is_stored_in_the_database_not_process_memory(client):
    assert (await _request_code(client, "+919000000301")).status_code == 200
    doc = await KVEntry.get_pymongo_collection().find_one({"_id": "otp:+919000000301"})
    assert doc is not None and doc["expires_at"] > utcnow()


async def test_login_code_is_single_use(client):
    await _request_code(client, "+919000000302")
    otp = await get_stored_otp("+919000000302")
    assert await verify_otp("+919000000302", otp) is True
    assert await verify_otp("+919000000302", otp) is False


async def test_expired_entries_are_ignored_before_the_ttl_sweep():
    await kv_store.set("k", "v", ex=60)
    await KVEntry.get_pymongo_collection().update_one(
        {"_id": "k"}, {"$set": {"expires_at": utcnow() - timedelta(seconds=1)}}
    )
    assert await kv_store.get("k") is None
    assert await kv_store.set_if_absent("k", "fresh", ex=60) is True
    assert await kv_store.get("k") == "fresh"


async def test_counter_counts_within_a_window():
    assert (await kv_store.incr("c", ex=60))[0] == 1
    assert (await kv_store.incr("c", ex=60))[0] == 2


# ---------- rate limits ----------

async def test_codes_per_phone_per_hour_are_limited(client, monkeypatch):
    monkeypatch.setattr(settings, "OTP_REQUESTS_PER_PHONE_PER_HOUR", 2)
    phone = "+919000000310"
    for _ in range(2):
        assert (await _request_code(client, phone)).status_code == 200
        await clear_otp_cooldown(phone)  # skip the 30 s resend wait
    response = await _request_code(client, phone)
    assert response.status_code == 429
    assert "this number" in response.json()["detail"]


async def test_early_resend_does_not_use_up_the_hourly_allowance(client, monkeypatch):
    monkeypatch.setattr(settings, "OTP_REQUESTS_PER_PHONE_PER_HOUR", 2)
    phone = "+919000000311"
    assert (await _request_code(client, phone)).status_code == 200
    for _ in range(3):  # taps during the cooldown
        assert (await _request_code(client, phone)).status_code == 429
    await clear_otp_cooldown(phone)
    assert (await _request_code(client, phone)).status_code == 200


async def test_code_requests_per_ip_are_limited_with_retry_after(client, monkeypatch):
    monkeypatch.setattr(settings, "OTP_REQUESTS_PER_IP_PER_HOUR", 2)
    assert (await _request_code(client, "+919000000320")).status_code == 200
    assert (await _request_code(client, "+919000000321")).status_code == 200
    response = await _request_code(client, "+919000000322")
    assert response.status_code == 429
    assert 0 < int(response.headers["retry-after"]) <= 3600
    # blocked before any account was created
    assert await User.find_one(User.phone_number == "+919000000322") is None


async def test_verify_attempts_per_ip_are_limited(client, monkeypatch):
    monkeypatch.setattr(settings, "OTP_VERIFY_PER_IP_PER_15MIN", 2)
    body = {"phone_number": "+919000000330", "otp": "000000"}
    assert (await client.post("/api/v1/auth/otp/verify", json=body)).status_code == 400
    assert (await client.post("/api/v1/auth/otp/verify", json=body)).status_code == 400
    assert (await client.post("/api/v1/auth/otp/verify", json=body)).status_code == 429


async def test_ai_calls_are_limited_per_user(client, monkeypatch):
    monkeypatch.setattr(settings, "AI_CALLS_PER_USER_PER_10MIN", 1)
    token = await register_and_login(client, "+919000000340", "buyer")
    files = {"audio": ("note.webm", b"not really audio", "audio/webm")}
    first = await client.post("/api/v1/fallbacks/voice-log", files=files, headers=auth(token))
    assert first.status_code != 429
    second = await client.post("/api/v1/fallbacks/voice-log", files=files, headers=auth(token))
    assert second.status_code == 429
    # another user has their own allowance
    other = await register_and_login(client, "+919000000341", "buyer")
    assert (await client.post("/api/v1/fallbacks/voice-log", files=files, headers=auth(other))).status_code != 429


async def test_ai_calls_before_login_are_limited_per_ip(client, monkeypatch):
    monkeypatch.setattr(settings, "AI_CALLS_PER_IP_PER_10MIN", 1)
    files = {"image": ("x.png", b"not an image", "image/png")}
    assert (await client.post("/api/v1/catalog/extract", files=files)).status_code != 429
    assert (await client.post("/api/v1/catalog/extract", files=files)).status_code == 429


async def test_ai_limit_needs_sign_in_first(client):
    files = {"audio": ("note.webm", b"x", "audio/webm")}
    assert (await client.post("/api/v1/fallbacks/voice-log", files=files)).status_code in (401, 403)


async def test_rate_limits_can_be_switched_off(client, monkeypatch):
    monkeypatch.setattr(settings, "RATE_LIMIT_ENABLED", False)
    monkeypatch.setattr(settings, "OTP_REQUESTS_PER_IP_PER_HOUR", 1)
    assert (await _request_code(client, "+919000000350")).status_code == 200
    assert (await _request_code(client, "+919000000351")).status_code == 200


def _request(headers: dict, host="10.0.0.1") -> Request:
    return Request({
        "type": "http", "method": "GET", "path": "/", "client": (host, 1234),
        "headers": [(k.lower().encode(), v.encode()) for k, v in headers.items()],
    })


def test_forwarded_ip_is_only_trusted_when_configured(monkeypatch):
    req = _request({"X-Forwarded-For": "6.6.6.6, 203.0.113.9"})
    assert client_ip(req) == "10.0.0.1"
    monkeypatch.setattr(settings, "TRUST_PROXY_HEADERS", True)
    # the proxy's own (last) entry, never the client-supplied first one
    assert client_ip(req) == "203.0.113.9"


# ---------- one account per phone number ----------

async def test_phone_number_is_unique_in_the_database():
    await User(phone_number="+919000000360", role=UserRole.BUYER).insert()
    with pytest.raises(DuplicateKeyError):
        await User(phone_number="+919000000360", role=UserRole.SELLER).insert()


async def test_first_login_race_reuses_the_account_created_meanwhile(client, monkeypatch):
    """Simulates two simultaneous first requests: the lookup misses, but the
    other request has inserted the user by the time this one inserts."""
    phone = "+919000000361"
    await User(phone_number=phone, role=UserRole.BUYER).insert()
    real_find_one = User.find_one
    calls = {"n": 0}

    def find_one_missing_first(*args, **kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            async def none():
                return None
            return none()
        return real_find_one(*args, **kwargs)

    monkeypatch.setattr(User, "find_one", find_one_missing_first)
    assert (await _request_code(client, phone)).status_code == 200
    monkeypatch.undo()
    assert await User.find(User.phone_number == phone).count() == 1


async def test_migration_replaces_old_non_unique_index():
    db = AsyncMongoMockClient()["migration_ok"]
    await db["users"].create_index("phone_number")
    await db["users"].insert_many([{"phone_number": "+911"}, {"phone_number": "+912"}])
    await _prepare_unique_phone_index(db)
    assert "phone_number_1" not in await db["users"].index_information()


async def test_migration_refuses_to_start_with_duplicate_numbers():
    db = AsyncMongoMockClient()["migration_dupes"]
    await db["users"].create_index("phone_number")
    await db["users"].insert_many([{"phone_number": "+911"}, {"phone_number": "+911"}])
    with pytest.raises(RuntimeError, match="more than one user"):
        await _prepare_unique_phone_index(db)
    # nothing was dropped
    assert "phone_number_1" in await db["users"].index_information()


# ---------- codes encrypted at rest ----------

async def test_login_code_is_encrypted_in_the_database(client):
    phone = "+919000000400"
    await _request_code(client, phone)
    code = await get_stored_otp(phone)
    raw = (await KVEntry.get_pymongo_collection().find_one({"_id": f"otp:{phone}"}))["value"]
    assert code and code not in raw


async def test_rotated_secret_invalidates_pending_codes(client, monkeypatch):
    phone = "+919000000401"
    await _request_code(client, phone)
    code = await get_stored_otp(phone)
    monkeypatch.setattr(settings, "JWT_SECRET_KEY", "a-completely-different-secret-key-for-this-test-0123456789")
    assert await verify_otp(phone, code) is False
    await clear_otp_cooldown(phone)
    assert (await _request_code(client, phone)).status_code == 200  # a fresh code is issued
    assert await verify_otp(phone, await get_stored_otp(phone)) is True


# ---------- a stranger can't lock the owner out ----------

def _from_ip(ip: str) -> dict:
    return {"X-Forwarded-For": ip}


async def _request_from(client, phone, ip):
    return await client.post("/api/v1/auth/otp/request",
                             json={"phone_number": phone, "role": "buyer"}, headers=_from_ip(ip))


async def test_resend_keeps_the_same_code_and_guess_count(client):
    phone = "+919000000410"
    await _request_code(client, phone)
    code = await get_stored_otp(phone)
    for _ in range(2):
        assert await verify_otp(phone, "000000") is False
    await clear_otp_cooldown(phone)
    await _request_code(client, phone)
    assert await get_stored_otp(phone) == code          # not replaced
    for _ in range(3):                                    # 2 + 3 = 5 wrong guesses
        assert await verify_otp(phone, "000000") is False
    assert await get_stored_otp(phone) is None           # burned: resending gave no extra guesses


async def test_code_close_to_expiry_is_replaced(client, monkeypatch):
    phone = "+919000000411"
    await _request_code(client, phone)
    code = await get_stored_otp(phone)
    monkeypatch.setattr(settings, "OTP_REUSE_MIN_REMAINING_SECONDS", 10_000)  # everything counts as "nearly expired"
    await clear_otp_cooldown(phone)
    await _request_code(client, phone)
    new_code = await get_stored_otp(phone)
    assert new_code is not None
    assert await verify_otp(phone, new_code) is True
    if new_code != code:  # 1-in-a-million chance the random code repeats
        assert await verify_otp(phone, code) is False


async def test_stranger_cannot_lock_out_the_owner(client, monkeypatch):
    monkeypatch.setattr(settings, "TRUST_PROXY_HEADERS", True)
    monkeypatch.setattr(settings, "OTP_REQUESTS_PER_PHONE_PER_IP_PER_HOUR", 2)
    phone = "+919000000420"

    assert (await _request_from(client, phone, "198.51.100.1")).status_code == 200   # owner
    owner_code = await get_stored_otp(phone)

    statuses = []
    for _ in range(4):                                                               # attacker
        statuses.append((await _request_from(client, phone, "203.0.113.66")).status_code)
        await kv_store.delete(f"otp_cooldown:{phone}:203.0.113.66")
    assert statuses == [200, 200, 429, 429]          # only the attacker's own allowance is used up

    assert await get_stored_otp(phone) == owner_code  # attacker requests didn't replace it
    await kv_store.delete(f"otp_cooldown:{phone}:198.51.100.1")
    assert (await _request_from(client, phone, "198.51.100.1")).status_code == 200   # owner still served
    assert await verify_otp(phone, owner_code) is True


async def test_overall_cap_per_number_across_ips(client, monkeypatch):
    monkeypatch.setattr(settings, "TRUST_PROXY_HEADERS", True)
    monkeypatch.setattr(settings, "OTP_REQUESTS_PER_PHONE_PER_HOUR", 3)
    phone = "+919000000421"
    statuses = [(await _request_from(client, phone, f"192.0.2.{i}")).status_code for i in range(1, 5)]
    assert statuses == [200, 200, 200, 429]


async def test_resend_wait_is_per_ip(client, monkeypatch):
    monkeypatch.setattr(settings, "TRUST_PROXY_HEADERS", True)
    phone = "+919000000422"
    assert (await _request_from(client, phone, "192.0.2.10")).status_code == 200
    assert (await _request_from(client, phone, "192.0.2.10")).status_code == 429
    assert (await _request_from(client, phone, "192.0.2.11")).status_code == 200


# ---------- old phone formats ----------

async def test_startup_normalises_legacy_phone_formats():
    from app.core.database import _normalize_stored_phone_numbers
    db = AsyncMongoMockClient()["legacy_formats"]
    await db["users"].insert_many([
        {"_id": "a", "phone_number": "9876543210"},
        {"_id": "b", "phone_number": "98765-43211"},
        {"_id": "c", "phone_number": "+919876543212"},
        {"_id": "d", "phone_number": "garbage"},
    ])
    await db["pending_transactions"].insert_one({"_id": "p", "counterparty_phone": "9876543213"})
    await _normalize_stored_phone_numbers(db)
    phones = {d["_id"]: d["phone_number"] async for d in db["users"].find()}
    assert phones == {"a": "+919876543210", "b": "+919876543211", "c": "+919876543212", "d": "garbage"}
    assert (await db["pending_transactions"].find_one({"_id": "p"}))["counterparty_phone"] == "+919876543213"


async def test_startup_refuses_when_formats_hide_a_duplicate():
    from app.core.database import _normalize_stored_phone_numbers
    db = AsyncMongoMockClient()["legacy_dupes"]
    await db["users"].insert_many([
        {"_id": "a", "phone_number": "+919876543210"},
        {"_id": "b", "phone_number": "9876543210"},
    ])
    with pytest.raises(RuntimeError, match="Nothing was changed"):
        await _normalize_stored_phone_numbers(db)
    assert (await db["users"].find_one({"_id": "b"}))["phone_number"] == "9876543210"


async def test_startup_refuses_when_two_legacy_rows_clean_up_to_one_number():
    from app.core.database import _normalize_stored_phone_numbers
    db = AsyncMongoMockClient()["legacy_pair"]
    await db["users"].insert_many([
        {"_id": "a", "phone_number": "98765 43210"},
        {"_id": "b", "phone_number": "9876543210"},
    ])
    with pytest.raises(RuntimeError):
        await _normalize_stored_phone_numbers(db)
    assert {d["phone_number"] async for d in db["users"].find()} == {"98765 43210", "9876543210"}
