import re

from motor.motor_asyncio import AsyncIOMotorClient
from beanie import init_beanie
from app.core.config import settings
from app.models.user import User
from app.models.shop import Shop
from app.models.prospect import ShopProspect
from app.models.catalog import Product
from app.models.order import Order
from app.models.payment import Payment
from app.models.ledger import LedgerEntry
from app.models.shadow_ledger import PendingTransaction
from app.models.kv import KVEntry
from app.models.ai_call import AICall
from app.core.logging_config import get_logger
from app.utils.validators import normalize_phone

logger = get_logger(__name__)

client: AsyncIOMotorClient | None = None
is_initialized: bool = False


async def init_db(mock_database=None, force_reload: bool = False):
    global client, is_initialized
    if is_initialized and not force_reload:
        return

    if mock_database is not None:
        database = mock_database
    else:
        # Fail a request after 5 s if the database can't be reached (the
        # driver's default is 30 s, which looks like a frozen app); the
        # error becomes a clear "temporarily unavailable" 503 (app.main).
        client_kwargs = {"serverSelectionTimeoutMS": 5000}
        if "mongodb+srv://" in settings.MONGODB_URL or "mongodb.net" in settings.MONGODB_URL:
            # Verify Atlas's TLS certificate against certifi's CA bundle
            # (fixes "certificate verify failed" on Windows/macOS Pythons)
            # instead of disabling verification.
            import certifi
            client_kwargs["tlsCAFile"] = certifi.where()
        client = AsyncIOMotorClient(settings.MONGODB_URL, **client_kwargs)
        database = client[settings.DATABASE_NAME]

    # Motor 3.x dynamic attribute routing returns an AsyncIOMotorDatabase for unknown
    # attributes like append_metadata instead of raising AttributeError, causing Beanie
    # to raise TypeError when attempting to invoke it. Patch with a no-op callable:
    if getattr(database, "client", None):
        try:
            database.client.append_metadata = lambda *args, **kwargs: None
        except Exception:
            pass

    await _normalize_stored_phone_numbers(database)
    await _prepare_unique_phone_index(database)

    await init_beanie(
        database=database,
        document_models=[
            User,
            Shop,
            ShopProspect,
            Product,
            Order,
            Payment,
            LedgerEntry,
            PendingTransaction,
            KVEntry,
            AICall,
        ],
    )
    is_initialized = True


_CANONICAL_PHONE = re.compile(r"^\+\d+$")


async def _normalize_stored_phone_numbers(database) -> None:
    """One-time clean-up: numbers saved before input was normalised (e.g.
    "98765 43210" or "9876543210") are rewritten to the canonical
    "+919876543210", so the unique index and login lookups see one number.

    Only rows NOT already canonical are read, so after the first run this
    is a single indexed query that returns nothing. Accounts are never
    merged: if a number's canonical form already belongs to another
    account, the app refuses to start and lists them for a human to merge.
    Pending udhar records (matched by number at sign-up) are fixed too."""
    users = database["users"]
    legacy = await users.find(
        {"phone_number": {"$not": _CANONICAL_PHONE}}, {"_id": 1, "phone_number": 1}
    ).to_list(None)

    conflicts, fixes, planned = [], [], set()
    for doc in legacy:
        old = doc.get("phone_number")
        new = normalize_phone(old) if isinstance(old, str) else old
        if not isinstance(new, str) or not _CANONICAL_PHONE.match(new):
            logger.warning("User %s has an unrecognised phone number format; left unchanged", doc["_id"])
            continue
        # Clashes with an existing account, or with another legacy row
        # that cleans up to the same number (e.g. "98765 43210" and "9876543210").
        if new in planned or await users.find_one({"phone_number": new, "_id": {"$ne": doc["_id"]}}, {"_id": 1}):
            conflicts.append((old, new))
        else:
            planned.add(new)
            fixes.append((doc["_id"], old, new))

    if conflicts:
        sample = ", ".join(f"{o!r} vs {n!r}" for o, n in conflicts[:5])
        raise RuntimeError(
            f"{len(conflicts)} account(s) are stored under a different format of a number that "
            f"another account already uses ({sample}{', ...' if len(conflicts) > 5 else ''}). "
            "Merge or delete the extra accounts, then restart. Nothing was changed."
        )
    for _id, old, new in fixes:
        await users.update_one({"_id": _id, "phone_number": old}, {"$set": {"phone_number": new}})
    if fixes:
        logger.warning("Normalised %d stored user phone number(s) to +91 format", len(fixes))

    pending = database["pending_transactions"]
    fixed_pending = 0
    async for doc in pending.find({"counterparty_phone": {"$not": _CANONICAL_PHONE}}, {"_id": 1, "counterparty_phone": 1}):
        old = doc.get("counterparty_phone")
        new = normalize_phone(old) if isinstance(old, str) else old
        if isinstance(new, str) and _CANONICAL_PHONE.match(new):
            await pending.update_one({"_id": doc["_id"]}, {"$set": {"counterparty_phone": new}})
            fixed_pending += 1
    if fixed_pending:
        logger.warning("Normalised %d pending udhar phone number(s) to +91 format", fixed_pending)


async def _prepare_unique_phone_index(database) -> None:
    """One-time migration: users.phone_number used to have a plain index;
    it is now unique (one account per number). MongoDB won't build the
    unique index over the old one of the same name, nor over duplicate
    numbers, so: refuse to start if duplicates exist (they need a human
    decision about which account to keep), otherwise drop the old index
    and let init_beanie create the unique one."""
    users = database["users"]
    existing = (await users.index_information()).get("phone_number_1")
    if existing and existing.get("unique"):
        return

    duplicates = await users.aggregate([
        {"$group": {"_id": "$phone_number", "count": {"$sum": 1}}},
        {"$match": {"count": {"$gt": 1}}},
        {"$limit": 20},
    ]).to_list(None)
    if duplicates:
        raise RuntimeError(
            f"Cannot enforce one account per phone number: {len(duplicates)}"
            f"{'+' if len(duplicates) == 20 else ''} phone number(s) belong to more than one user "
            "(e.g. created by simultaneous first logins). Merge or delete the extra accounts, "
            "then restart. Find them with: db.users.aggregate([{$group:{_id:'$phone_number',"
            "n:{$sum:1}}},{$match:{n:{$gt:1}}}])"
        )
    if existing:
        logger.warning("Replacing the non-unique users.phone_number index with a unique one")
        await users.drop_index("phone_number_1")


async def get_db_session():
    """Deprecated: Beanie models manage asynchronous collection sessions globally.
    Yields None for existing routes until fully cleaned."""
    yield None
