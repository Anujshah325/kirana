from datetime import datetime
from beanie import Document
from pymongo import ASCENDING, IndexModel


class KVEntry(Document):
    """Short-lived key/value data shared by every server process: login
    codes, their resend cooldowns and wrong-guess counters, and rate-limit
    counters. Kept in MongoDB (not process memory) so codes survive a
    restart and limits hold across several workers/instances.

    Rows expire through a TTL index on `expires_at`. MongoDB's TTL sweep
    runs about once a minute, so readers also check `expires_at` themselves
    (see app.core.kv_store)."""

    id: str  # the key, e.g. "otp:+919876543210"
    value: str | int
    expires_at: datetime

    class Settings:
        name = "kv_store"
        indexes = [IndexModel([("expires_at", ASCENDING)], expireAfterSeconds=0, name="expires_at_ttl")]
