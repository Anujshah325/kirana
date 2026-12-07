from datetime import datetime, timezone


def utcnow() -> datetime:
    """Naive UTC "now" (the same value datetime.utcnow() gave, without the
    Python 3.12 deprecation). Kept naive so it compares cleanly with the
    naive datetimes MongoDB returns."""
    return datetime.now(timezone.utc).replace(tzinfo=None)
