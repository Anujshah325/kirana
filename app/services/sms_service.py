import httpx
from app.core.config import settings
from app.core.logging_config import get_logger

logger = get_logger(__name__)


async def send_otp_sms(phone_number: str, otp: str) -> bool:
    """Delivers the OTP via Fast2SMS's Dev API OTP route.
    No DLT registration is required for the OTP route, making it
    perfect for testing and early-stage development.

    Dev fallback (DEBUG=true only): if FAST2SMS_API_KEY isn't set, the
    OTP is logged instead of sent. Outside DEBUG the call fails.
    Swap this for MSG91 or another provider by replacing the body of
    this function only — nothing else in the app needs to change.
    """
    if not settings.FAST2SMS_API_KEY:
        if not settings.DEBUG:
            logger.error("Cannot send OTP SMS to %s: FAST2SMS_API_KEY not configured", phone_number)
            return False
        logger.info(
            "Fast2SMS not configured -- OTP for %s is %s (dev fallback, not actually sent via SMS)",
            phone_number, otp,
        )
        return True

    # Fast2SMS expects a 10-digit number without country code or leading '+'
    clean_number = phone_number.lstrip("+")
    if clean_number.startswith("91") and len(clean_number) == 12:
        clean_number = clean_number[2:]  # strip country code 91

    async with httpx.AsyncClient(timeout=10) as client:
        try:
            response = await client.post(
                "https://www.fast2sms.com/dev/bulkV2",
                headers={"Authorization": settings.FAST2SMS_API_KEY},
                json={
                    "route": "otp",
                    "variables_values": otp,
                    "numbers": clean_number,
                },
            )
            response.raise_for_status()
            data = response.json()
            if not data.get("return"):
                logger.error("Fast2SMS rejected OTP send for %s: %s", phone_number, data)
                return False
            return True
        except httpx.HTTPStatusError as exc:
            logger.error(
                "Fast2SMS rejected OTP send for %s: status=%s body=%s",
                phone_number, exc.response.status_code, exc.response.text,
            )
            return False
        except httpx.HTTPError as exc:
            logger.error("Fast2SMS request failed for %s: %s", phone_number, exc)
            return False
