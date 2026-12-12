import re
from app.utils.constants import PHONE_REGEX


def is_valid_phone(phone_number: str) -> bool:
    return bool(re.match(PHONE_REGEX, phone_number))


def normalize_phone(value: str) -> str:
    """Strips spaces/dashes and adds +91 to a bare 10-digit Indian
    mobile number, so the same person isn't stored as both
    "9876543210" and "+919876543210" (users log in as +91...)."""
    value = re.sub(r"[\s\-()]", "", value or "")
    if re.fullmatch(r"[6-9]\d{9}", value):
        value = "+91" + value
    return value


def check_phone(value: str) -> str:
    """Pydantic field validator: required phone number."""
    value = normalize_phone(value)
    if not is_valid_phone(value):
        raise ValueError("Invalid phone number")
    return value


_SAFE_URL = re.compile(r"^(https?://|/)\S+$", re.IGNORECASE)
MAX_URL_LENGTH = 2000


def check_optional_url(value: str | None) -> str | None:
    """Pydantic field validator for image/QR links shown in the apps:
    only http(s) links or this server's own /media paths. Blocks
    "javascript:"/"data:" links and other junk (blank -> None)."""
    if value is None or not value.strip():
        return None
    value = value.strip()
    if len(value) > MAX_URL_LENGTH or not _SAFE_URL.match(value) or value.startswith("//"):
        raise ValueError("Must be an http(s) link")
    return value


def check_name(value: str | None) -> str | None:
    """Trims a display name; a whitespace-only name is rejected."""
    if value is None:
        return None
    value = value.strip()
    if not value:
        raise ValueError("Can't be blank")
    return value


def check_optional_phone(value: str | None) -> str | None:
    """Pydantic field validator: optional phone number (blank -> None)."""
    if value is None or not value.strip():
        return None
    return check_phone(value)
