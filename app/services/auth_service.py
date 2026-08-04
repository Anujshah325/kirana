from app.core.redis_client import redis_client
from app.core.security import generate_otp
from app.core.config import settings
from app.services.sms_service import send_otp_sms


async def request_otp(phone_number: str) -> bool:
    """Generates an OTP, stores it in Redis with a TTL, and hands it
    off to the SMS provider. Returns False if delivery failed, so the
    caller (the API route) can surface an error instead of silently
    telling the user "OTP sent" when it wasn't."""
    otp = generate_otp()
    await redis_client.set(f"otp:{phone_number}", otp, ex=settings.OTP_EXPIRE_SECONDS)
    return await send_otp_sms(phone_number, otp)


async def verify_otp(phone_number: str, otp: str) -> bool:
    stored = await redis_client.get(f"otp:{phone_number}")
    if stored is None or stored != otp:
        return False
    await redis_client.delete(f"otp:{phone_number}")
    return True
