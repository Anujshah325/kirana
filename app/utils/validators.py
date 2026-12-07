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


def check_optional_phone(value: str | None) -> str | None:
    """Pydantic field validator: optional phone number (blank -> None)."""
    if value is None or not value.strip():
        return None
    return check_phone(value)
