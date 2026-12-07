import asyncio
import smtplib
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from app.core.config import settings
from app.core.logging_config import get_logger

logger = get_logger(__name__)


def _send_email_sync(recipient: str, subject: str, html_body: str) -> bool:
    try:
        msg = MIMEMultipart("alternative")
        msg["Subject"] = subject
        msg["From"] = f"{settings.APP_NAME} <{settings.SMTP_USER}>"
        msg["To"] = recipient

        msg.attach(MIMEText(html_body, "html"))

        with smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=10) as server:
            server.starttls()
            server.login(settings.SMTP_USER, settings.SMTP_PASSWORD.replace(" ", ""))
            server.send_message(msg)
        return True
    except Exception as exc:
        logger.error("Failed to send SMTP email to %s: %s", recipient, exc)
        return False


async def send_otp_email(email: str | None, otp: str, phone_number: str) -> bool:
    """Delivers the verification OTP via Gmail/SMTP email.
    
    Dev fallback (DEBUG=true only): if SMTP isn't configured, no email was
    given, or delivery fails, the OTP is logged instead so local testing can
    proceed. Outside DEBUG it is never logged — the call just fails.
    """
    if not settings.SMTP_USER or not settings.SMTP_PASSWORD or not email:
        if not settings.DEBUG:
            logger.error("Cannot send OTP email: SMTP not configured or no email for %s", phone_number)
            return False
        logger.info(
            "Gmail/SMTP not configured (or no email provided) -- OTP for %s (phone: %s) is %s (dev fallback)",
            email or "unspecified-email", phone_number, otp,
        )
        return True

    subject = f"{otp} is your Priceback verification code"
    html_body = f"""
    <div style="font-family: Arial, sans-serif; max-width: 500px; margin: 0 auto; padding: 24px; border: 1px solid #e0e0e0; border-radius: 12px; background-color: #ffffff;">
        <h2 style="color: #4f46e5; margin-top: 0; font-size: 20px;">Priceback</h2>
        <p style="color: #333333; font-size: 15px; line-height: 1.5;">
            Hello,<br/><br/>
            Please use the following 6-digit One-Time Password (OTP) to complete your verification for phone number <strong>{phone_number}</strong>:
        </p>
        <div style="text-align: center; margin: 28px 0;">
            <span style="display: inline-block; padding: 14px 32px; background: linear-gradient(135deg, #4f46e5 0%, #7c3aed 100%); color: #ffffff; font-size: 28px; font-weight: bold; letter-spacing: 6px; border-radius: 8px;">
                {otp}
            </span>
        </div>
        <p style="color: #666666; font-size: 13px; margin-bottom: 0;">
            This verification code is valid for {settings.OTP_EXPIRE_SECONDS // 60} minutes. If you did not request this login, please ignore this email.
        </p>
    </div>
    """

    result = await asyncio.to_thread(_send_email_sync, email, subject, html_body)
    if not result:
        if not settings.DEBUG:
            return False
        # DEBUG only: SMTP network failure on a dev machine — log the OTP so
        # testing can proceed.
        logger.warning(
            "SMTP delivery failed to %s (phone: %s) — dev fallback: OTP is logged below.",
            email, phone_number,
        )
        logger.warning(">>> DEV OTP FOR %s: %s <<<", phone_number, otp)
        return True
    return result
