import base64
import hashlib
import hmac

from cryptography.fernet import Fernet, InvalidToken

from app.core import kv_store, rate_limit
from app.core.security import generate_otp
from app.core.config import settings
from app.core.exceptions import AppException
from app.services.sms_service import send_otp_sms
from app.services.email_service import send_otp_email
from app.utils.time import utcnow

# Login codes live in MongoDB (app.core.kv_store), not process memory: they
# survive a restart/deploy and work when several workers serve requests.
# They are stored ENCRYPTED (key derived from JWT_SECRET_KEY), so someone
# who can read the database still can't read live login codes. Encryption
# (not a one-way hash) is needed because a still-valid code is re-sent
# rather than replaced -- see request_otp.


def _otp_key(phone_number: str) -> str:
    return f"otp:{phone_number}"


def _attempts_key(phone_number: str) -> str:
    return f"otp_attempts:{phone_number}"


def _cooldown_key(phone_number: str, ip: str) -> str:
    return f"otp_cooldown:{phone_number}:{ip}"


def _fernet() -> Fernet:
    key = hmac.new(settings.JWT_SECRET_KEY.encode(), b"priceback-otp-at-rest-v1", hashlib.sha256).digest()
    return Fernet(base64.urlsafe_b64encode(key))


def _encrypt(code: str) -> str:
    return _fernet().encrypt(code.encode()).decode()


def _decrypt(token) -> str | None:
    try:
        return _fernet().decrypt(str(token).encode()).decode()
    except InvalidToken:
        # Signing key rotated (or a pre-encryption plaintext row): treat
        # as no code; the user just requests a new one.
        return None


async def current_code(phone_number: str) -> tuple[str, int] | None:
    """The live login code for a number and its seconds left, or None."""
    entry = await kv_store.get_entry(_otp_key(phone_number))
    if entry is None:
        return None
    token, expires_at = entry
    code = _decrypt(token)
    if code is None:
        return None
    return code, int((expires_at - utcnow()).total_seconds())


async def request_otp(phone_number: str, email: str | None = None, ip: str = "unknown") -> bool:
    """Delivers a login code by email (or SMS if there is no email).
    Returns False if delivery failed.

    Abuse limits, designed so a stranger can't lock someone out:
      * resend wait and an hourly cap per (number, IP): one person
        hammering a number only uses up their own allowance;
      * a higher overall hourly cap per number bounds SMS/email cost even
        across many IPs;
      * a code that is still valid is RE-SENT, not replaced, so requests
        from someone else never invalidate the code the owner is typing.
        Its expiry and wrong-guess count are kept, so re-sending can't be
        used to get extra guesses."""
    if not await kv_store.set_if_absent(_cooldown_key(phone_number, ip), 1, ex=settings.OTP_RESEND_COOLDOWN_SECONDS):
        raise AppException(429, "Please wait a few seconds before requesting another code")
    # Counted only once the resend wait passed, so an early tap on
    # "resend" doesn't eat into the hourly allowance.
    await rate_limit.hit(
        f"otp_req:phone_ip:{phone_number}:{ip}", settings.OTP_REQUESTS_PER_PHONE_PER_IP_PER_HOUR, 3600,
        "Too many codes requested for this number. Please try again later.",
    )
    await rate_limit.hit(
        f"otp_req:phone:{phone_number}", settings.OTP_REQUESTS_PER_PHONE_PER_HOUR, 3600,
        "Too many codes requested for this number. Please try again later.",
    )

    live = await current_code(phone_number)
    if live is not None and live[1] >= settings.OTP_REUSE_MIN_REMAINING_SECONDS:
        otp = live[0]
    else:
        otp = generate_otp()
        await kv_store.set(_otp_key(phone_number), _encrypt(otp), ex=settings.OTP_EXPIRE_SECONDS)
        await kv_store.delete(_attempts_key(phone_number))

    if email:
        return await send_otp_email(email, otp, phone_number)
    return await send_otp_sms(phone_number, otp)


async def verify_otp(phone_number: str, otp: str) -> bool:
    entry = await kv_store.get_entry(_otp_key(phone_number))
    if entry is None:
        return False
    token, _ = entry
    code = _decrypt(token)

    if code is None or not hmac.compare_digest(code, otp or ""):
        attempts, _ = await kv_store.incr(_attempts_key(phone_number), ex=settings.OTP_EXPIRE_SECONDS)
        if attempts >= settings.OTP_MAX_ATTEMPTS:
            # Burn the code: a 6-digit OTP must not be brute-forceable.
            await kv_store.delete(_otp_key(phone_number))
            await kv_store.delete(_attempts_key(phone_number))
        return False

    # Consume the code atomically: of two simultaneous correct submissions
    # only one gets a token.
    if not await kv_store.pop_if_equals(_otp_key(phone_number), token):
        return False
    await kv_store.delete(_attempts_key(phone_number))
    return True
