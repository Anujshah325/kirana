import re
from app.utils.constants import PHONE_REGEX


def is_valid_phone(phone_number: str) -> bool:
    return bool(re.match(PHONE_REGEX, phone_number))
