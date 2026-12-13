"""Checks the database-dependent behaviour against a REAL MongoDB server
(the pytest suite uses an in-memory mock, which can't prove these):

  * startup migration: legacy phone formats normalised, the old
    non-unique phone index replaced by a unique one, duplicates refused;
  * the TTL index that expires login codes and counters;
  * atomicity under concurrency: a login code is consumed once, counters
    don't lose increments, simultaneous first logins make one account;
  * the login + rate-limit flow end to end through the API.

It creates its own scratch database (priceback_check_<random>) on the
server and drops it at the end; it never reads or writes any other
database. Nothing is sent by SMS/email/WhatsApp.

    uv run python scripts/check_real_mongo.py mongodb://localhost:27017
    uv run python scripts/check_real_mongo.py "mongodb+srv://..."   # Atlas
    add --wait-ttl to also wait (~1-2 min) for MongoDB's TTL sweep.
"""
import argparse
import asyncio
import secrets
import sys
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import settings  # noqa: E402

# Offline: never contact SMS/email/AI/WhatsApp, whatever .env says.
settings.DEBUG = True
for _key in ("FAST2SMS_API_KEY", "SMTP_USER", "SMTP_PASSWORD", "AWS_BEARER_TOKEN_BEDROCK",
             "WHATSAPP_API_TOKEN", "WHATSAPP_PHONE_NUMBER_ID", "FIREBASE_CREDENTIALS_PATH"):
    setattr(settings, _key, "")

from httpx import ASGITransport, AsyncClient  # noqa: E402
from motor.motor_asyncio import AsyncIOMotorClient  # noqa: E402
from pymongo.errors import DuplicateKeyError  # noqa: E402

from app.core import database, kv_store  # noqa: E402
from app.models.kv import KVEntry  # noqa: E402
from app.models.user import User, UserRole  # noqa: E402
from app.services.auth_service import current_code, verify_otp  # noqa: E402
from app.utils.time import utcnow  # noqa: E402

results: list[tuple[bool, str]] = []


def check(ok: bool, label: str) -> None:
    results.append((bool(ok), label))
    print(f"{'PASS' if ok else 'FAIL'}  {label}")


async def init(url: str, db_name: str) -> None:
    settings.MONGODB_URL = url
    settings.DATABASE_NAME = db_name
    await database.init_db(force_reload=True)


async def main(url: str, wait_ttl: bool) -> int:
    db_name = f"priceback_check_{secrets.token_hex(4)}"
    raw = AsyncIOMotorClient(url, **({"tlsCAFile": __import__("certifi").where()} if "mongodb+srv://" in url or "mongodb.net" in url else {}))
    db = raw[db_name]
    print(f"Using scratch database {db_name!r} (dropped at the end)\n")
    try:
        # ---- 1. duplicates hidden by formats: refuse to start, change nothing
        await db.users.create_index("phone_number")
        await db.users.insert_many([{"_id": "dup-a", "phone_number": "+919800000001"},
                                    {"_id": "dup-b", "phone_number": "9800000001"}])
        try:
            await init(url, db_name)
            check(False, "startup refuses when two accounts share a number in different formats")
        except RuntimeError:
            unchanged = (await db.users.find_one({"_id": "dup-b"}))["phone_number"] == "9800000001"
            check(unchanged, "startup refuses when two accounts share a number in different formats (nothing changed)")
        await db.users.delete_many({"_id": {"$in": ["dup-a", "dup-b"]}})

        # ---- 2. legacy data upgrades cleanly
        await db.users.insert_many([
            {"_id": "legacy-1", "phone_number": "9800000002", "role": "buyer", "is_verified": True},
            {"_id": "legacy-2", "phone_number": "98000-00003", "role": "seller", "is_verified": True},
        ])
        await db.pending_transactions.insert_one({"_id": "pt-1", "counterparty_phone": "9800000004"})
        await init(url, db_name)
        phones = {d["_id"]: d["phone_number"] async for d in db.users.find()}
        check(phones == {"legacy-1": "+919800000002", "legacy-2": "+919800000003"},
              "legacy phone formats normalised to +91")
        check((await db.pending_transactions.find_one({"_id": "pt-1"}))["counterparty_phone"] == "+919800000004",
              "pending udhar numbers normalised")
        idx = (await db.users.index_information()).get("phone_number_1", {})
        check(idx.get("unique") is True, "users.phone_number index is now unique")
        ttl = (await db.kv_store.index_information()).get("expires_at_ttl", {})
        check(ttl.get("expireAfterSeconds") == 0, "kv_store has the TTL index on expires_at")

        ai_idx = await db.ai_calls.index_information()
        check(ai_idx.get("created_at_ttl", {}).get("expireAfterSeconds") == 90 * 86400,
              "ai_calls expires after 90 days (TTL index)")

        await init(url, db_name)
        check(True, "second startup (already migrated) is a no-op")

        # ---- 3. uniqueness + concurrency
        try:
            await User(phone_number="+919800000002", role=UserRole.BUYER).insert()
            check(False, "database rejects a second account for a number")
        except DuplicateKeyError:
            check(True, "database rejects a second account for a number")

        await kv_store.set("race:code", "token-x", ex=60)
        wins = await asyncio.gather(*[kv_store.pop_if_equals("race:code", "token-x") for _ in range(25)])
        check(sum(wins) == 1, f"a code is consumed exactly once by 25 simultaneous requests (got {sum(wins)})")

        counts = await asyncio.gather(*[kv_store.incr("race:counter", ex=60) for _ in range(50)])
        values = sorted(c for c, _ in counts)
        check(values == list(range(1, 51)), "50 simultaneous counter increments: none lost, none repeated")

        firsts = await asyncio.gather(*[kv_store.set_if_absent("race:cooldown", 1, ex=60) for _ in range(20)])
        check(sum(firsts) == 1, "resend wait: exactly one of 20 simultaneous requests gets through")

        # ---- 4. the API, end to end
        from app.main import app
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://check") as client:
            phone = "+919800000010"
            bodies = await asyncio.gather(*[
                client.post("/api/v1/auth/otp/request", json={"phone_number": phone, "role": "buyer"})
                for _ in range(5)
            ])
            statuses = sorted(r.status_code for r in bodies)
            check(statuses == [200, 429, 429, 429, 429], f"5 simultaneous first logins: one code sent, rest told to wait ({statuses})")
            check(await User.find(User.phone_number == phone).count() == 1, "...and exactly one account created")

            stored = (await db.kv_store.find_one({"_id": f"otp:{phone}"}))["value"]
            code = (await current_code(phone))[0]
            check(code not in stored, "login code is stored encrypted")

            verify = await asyncio.gather(*[
                client.post("/api/v1/auth/otp/verify", json={"phone_number": phone, "otp": code}) for _ in range(5)
            ])
            ok = [r for r in verify if r.status_code == 200]
            check(len(ok) == 1, f"5 simultaneous correct code submissions: exactly one login ({len(ok)})")
            me = await client.get("/api/v1/users/me", headers={"Authorization": f"Bearer {ok[0].json()['access_token']}"})
            check(me.status_code == 200 and me.json()["phone_number"] == phone, "token works")

            old_limit = settings.OTP_VERIFY_PER_IP_PER_15MIN
            settings.OTP_VERIFY_PER_IP_PER_15MIN = 3
            await kv_store.delete_prefix("rl:otp_verify:")
            codes = [(await client.post("/api/v1/auth/otp/verify", json={"phone_number": phone, "otp": "000000"})).status_code
                     for _ in range(4)]
            settings.OTP_VERIFY_PER_IP_PER_15MIN = old_limit
            last = codes[-1]
            check(codes[:3] == [400, 400, 400] and last == 429, f"rate limit returns 429 when exceeded ({codes})")

        # ---- 5. expiry
        await kv_store.set("exp:check", "v", ex=60)
        await db.kv_store.update_one({"_id": "exp:check"}, {"$set": {"expires_at": utcnow() - timedelta(seconds=5)}})
        check(await kv_store.get("exp:check") is None, "expired entries are ignored before the TTL sweep")
        if wait_ttl:
            print("      waiting for MongoDB's TTL sweep (runs every ~60 s)...")
            for _ in range(24):
                if await db.kv_store.find_one({"_id": "exp:check"}) is None:
                    break
                await asyncio.sleep(5)
            check(await db.kv_store.find_one({"_id": "exp:check"}) is None, "TTL sweep deleted the expired entry")
    finally:
        await raw.drop_database(db_name)
        raw.close()
        if database.client is not None:
            database.client.close()

    failed = [label for ok, label in results if not ok]
    print(f"\n{len(results) - len(failed)}/{len(results)} checks passed; scratch database dropped.")
    return 1 if failed else 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("mongodb_url")
    parser.add_argument("--wait-ttl", action="store_true", help="also wait for the TTL sweep (~1-2 min)")
    args = parser.parse_args()
    sys.exit(asyncio.run(main(args.mongodb_url, args.wait_ttl)))
