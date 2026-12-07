import secrets
from datetime import timedelta
from jose import jwt, JWTError
from app.core.config import settings
from app.utils.time import utcnow


def generate_otp() -> str:
    # `secrets`, not `random`: OTPs must not be predictable.
    return "".join(secrets.choice("0123456789") for _ in range(settings.OTP_LENGTH))


def create_access_token(subject: str, role: str) -> str:
    expire = utcnow() + timedelta(minutes=settings.JWT_EXPIRE_MINUTES)
    payload = {"sub": subject, "role": role, "exp": expire}
    return jwt.encode(payload, settings.JWT_SECRET_KEY, algorithm=settings.JWT_ALGORITHM)


def decode_access_token(token: str) -> dict | None:
    try:
        return jwt.decode(token, settings.JWT_SECRET_KEY, algorithms=[settings.JWT_ALGORITHM])
    except JWTError:
        return None
