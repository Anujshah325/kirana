from app.core.redis_client import redis_client
from app.core.security import generate_otp
from app.core.config import settings
from app.services.sms_service import send_otp_sms
from app.services.email_service import send_otp_email


async def request_otp(phone_number: str, email: str | None = None) -> bool:
    """Generates an OTP, stores it in Redis with a TTL, and delivers it via Gmail/email
    (or falls back to SMS if no email was specified). Returns False if delivery failed."""
    otp = generate_otp()
    await redis_client.set(f"otp:{phone_number}", otp, ex=settings.OTP_EXPIRE_SECONDS)
    if email:
        return await send_otp_email(email, otp, phone_number)
    return await send_otp_sms(phone_number, otp)


async def verify_otp(phone_number: str, otp: str) -> bool:
    stored = await redis_client.get(f"otp:{phone_number}")
    if stored is None or stored != otp:
        return False
    await redis_client.delete(f"otp:{phone_number}")
    return True
