import re
from pydantic import BaseModel, field_validator
from app.models.user import UserRole
from app.utils.validators import check_phone as _check_phone


_EMAIL_RE = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")


def _check_email(value: str | None) -> str | None:
    if value is None or not value.strip():
        return None
    value = value.strip()
    if not _EMAIL_RE.match(value):
        raise ValueError("Invalid email address")
    return value


class OTPRequest(BaseModel):
    phone_number: str
    role: UserRole
    email: str | None = None

    _phone = field_validator("phone_number")(_check_phone)
    _email = field_validator("email")(_check_email)


class OTPVerify(BaseModel):
    phone_number: str
    otp: str
    email: str | None = None

    _phone = field_validator("phone_number")(_check_phone)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
