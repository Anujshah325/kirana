import time


class InMemoryOTPStore:
    """Drop-in async replacement for the Redis client.

    Provides the same ``set`` / ``get`` / ``delete`` interface used by
    ``auth_service.py`` so that no other code needs to change.  OTPs
    are stored in a plain dict with a monotonic-clock expiry, matching
    the TTL behaviour Redis provided.

    This is safe for a single-process deployment (single EC2 instance)
    which is our target environment.  If you ever scale to multiple
    processes/instances you should switch back to a shared Redis or a
    similar out-of-process store.
    """

    def __init__(self) -> None:
        # key -> (value, expires_at_monotonic)
        self._store: dict[str, tuple[str, float]] = {}

    async def set(self, key: str, value: str, ex: int | None = None) -> None:
        """Store *value* under *key*, optionally expiring after *ex* seconds."""
        expires_at = time.monotonic() + ex if ex is not None else float("inf")
        self._store[key] = (value, expires_at)

    async def get(self, key: str) -> str | None:
        """Return the stored value, or ``None`` if missing / expired."""
        entry = self._store.get(key)
        if entry is None:
            return None
        value, expires_at = entry
        if time.monotonic() > expires_at:
            del self._store[key]
            return None
        return value

    async def delete(self, key: str) -> None:
        """Remove *key* from the store (no-op if absent)."""
        self._store.pop(key, None)


# Module-level singleton — imported by auth_service.py
redis_client = InMemoryOTPStore()
