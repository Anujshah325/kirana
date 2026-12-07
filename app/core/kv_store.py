"""Shared, expiring key/value store backed by MongoDB (see KVEntry).

Replaces the old in-process dict (app/core/redis_client.py), which lost
every pending login code on restart and couldn't be shared between
workers. Every operation is a single atomic MongoDB call, so concurrent
requests can't both consume a login code or slip past a counter."""
import re
from datetime import datetime, timedelta

from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError

from app.models.kv import KVEntry
from app.utils.time import utcnow


def _coll():
    return KVEntry.get_pymongo_collection()


def _expiry(seconds: int) -> datetime:
    return utcnow() + timedelta(seconds=seconds)


async def _drop_if_expired(key: str) -> None:
    # The TTL sweep can lag up to ~60 s; clear a stale row before reusing its key.
    await _coll().delete_one({"_id": key, "expires_at": {"$lte": utcnow()}})


async def get(key: str):
    doc = await _coll().find_one({"_id": key, "expires_at": {"$gt": utcnow()}})
    return doc["value"] if doc else None


async def get_entry(key: str):
    """(value, expires_at) of a live key, or None."""
    doc = await _coll().find_one({"_id": key, "expires_at": {"$gt": utcnow()}})
    return (doc["value"], doc["expires_at"]) if doc else None


async def delete_prefix(prefix: str) -> None:
    await _coll().delete_many({"_id": {"$regex": "^" + re.escape(prefix)}})


async def set(key: str, value, ex: int) -> None:
    await _coll().update_one(
        {"_id": key}, {"$set": {"value": value, "expires_at": _expiry(ex)}}, upsert=True
    )


async def delete(key: str) -> None:
    await _coll().delete_one({"_id": key})


async def set_if_absent(key: str, value, ex: int) -> bool:
    """Stores the value only if the key isn't already live. Returns False
    if it was (used for cooldowns: the check and the set are one step)."""
    await _drop_if_expired(key)
    try:
        await _coll().insert_one({"_id": key, "value": value, "expires_at": _expiry(ex)})
        return True
    except DuplicateKeyError:
        return False


async def pop_if_equals(key: str, value) -> bool:
    """Atomically deletes the key if it is live and holds `value`. Only one
    of several concurrent callers can succeed (single-use login codes)."""
    doc = await _coll().find_one_and_delete({"_id": key, "value": value, "expires_at": {"$gt": utcnow()}})
    return doc is not None


async def incr(key: str, ex: int) -> tuple[int, datetime]:
    """Adds 1 to a counter that starts a fresh `ex`-second window when it
    doesn't exist (fixed window). Returns (new count, window end)."""
    await _drop_if_expired(key)
    for _ in range(3):
        try:
            doc = await _coll().find_one_and_update(
                {"_id": key},
                {"$inc": {"value": 1}, "$setOnInsert": {"expires_at": _expiry(ex)}},
                upsert=True,
                return_document=ReturnDocument.AFTER,
            )
            return int(doc["value"]), doc["expires_at"]
        except DuplicateKeyError:
            # Two first hits raced on the upsert; the loser retries as an update.
            continue
    raise RuntimeError(f"Could not update counter {key!r}")
