from typing import Literal

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_DEFAULT_JWT_SECRET = "change-me-in-production"


class Settings(BaseSettings):
    # Blank values in .env mean "use the default below".
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", env_ignore_empty=True)

    # App
    APP_NAME: str = "Priceback"
    DEBUG: bool = False
    API_V1_PREFIX: str = "/api/v1"

    # Database (MongoDB)
    MONGODB_URL: str = "mongodb://localhost:27017"
    DATABASE_NAME: str = "smart_commerce"


    # JWT
    JWT_SECRET_KEY: str = _DEFAULT_JWT_SECRET
    JWT_ALGORITHM: str = "HS256"
    JWT_EXPIRE_MINUTES: int = 60 * 24 * 7  # 7 days

    # OTP
    OTP_EXPIRE_SECONDS: int = 300
    OTP_LENGTH: int = 6
    OTP_MAX_ATTEMPTS: int = 5          # wrong guesses before the code is burned
    OTP_RESEND_COOLDOWN_SECONDS: int = 30
    # A code with at least this long left is re-sent instead of replaced.
    OTP_REUSE_MIN_REMAINING_SECONDS: int = 60
    # How login codes are delivered:
    #   "email"        - by email only; every login must give an email (use
    #                    this while no SMS provider is set up)
    #   "email_or_sms" - by email when the account has one, otherwise by SMS
    #                    (needs FAST2SMS_API_KEY)
    OTP_DELIVERY: Literal["email", "email_or_sms"] = "email"

    # Admin dashboard (/admin in the web app). Comma-separated phone
    # numbers allowed to sign in as admin, e.g. "+919876543210,+919812345678"
    # (a bare 10-digit number is read as Indian). Removing a number here
    # takes away its admin access on the next request.
    ADMIN_PHONES: str = ""

    # Rate limits (stored in MongoDB, shared by all workers). Per-IP
    # limits are generous because many mobile users share one IP (CGNAT).
    RATE_LIMIT_ENABLED: bool = True
    # Per (number, IP): what one person can do to one number. The overall
    # per-number cap is higher so a stranger can't lock the owner out.
    OTP_REQUESTS_PER_PHONE_PER_IP_PER_HOUR: int = 5
    OTP_REQUESTS_PER_PHONE_PER_HOUR: int = 30
    OTP_REQUESTS_PER_IP_PER_HOUR: int = 60
    OTP_VERIFY_PER_IP_PER_15MIN: int = 60
    AI_CALLS_PER_USER_PER_10MIN: int = 30
    AI_CALLS_PER_IP_PER_10MIN: int = 60    # AI endpoints usable before login
    # Set True only when the app runs behind your own reverse proxy (nginx
    # etc.) that sets X-Forwarded-For; otherwise clients could fake their IP.
    TRUST_PROXY_HEADERS: bool = False

    # AI services: Amazon Bedrock is the only provider. Calls go through
    # Bedrock's OpenAI-compatible endpoint in AWS_REGION, authenticated
    # with a Bedrock API key.
    LLM_PROVIDER: Literal["bedrock"] = "bedrock"
    AWS_BEARER_TOKEN_BEDROCK: str = ""  # Bedrock API key (never commit it)
    BEDROCK_MODEL: str = "nvidia.nemotron-super-3-120b"  # text: order + voice-log parsing
    VISION_MODEL: str = "moonshotai.kimi-k2.5"           # images: product label, banner, bill
    # Blank = https://bedrock-mantle.<AWS_REGION>.api.aws/v1
    BEDROCK_BASE_URL: str = ""
    AI_MAX_RETRIES: int = 1            # network retries by the SDK (timeouts, 429, 5xx)
    AI_CALL_LOGGING: bool = True       # keep an AICall record of every model call

    # SMS / OTP delivery (Fast2SMS Dev API)
    FAST2SMS_API_KEY: str = ""

    # Email / OTP delivery via Gmail / SMTP
    SMTP_HOST: str = "smtp.gmail.com"
    SMTP_PORT: int = 587
    SMTP_USER: str = ""
    SMTP_PASSWORD: str = ""

    # Push notifications (Firebase Cloud Messaging)
    FIREBASE_CREDENTIALS_PATH: str = ""

    # Payments
    RAZORPAY_KEY_ID: str = ""
    RAZORPAY_KEY_SECRET: str = ""
    RAZORPAY_WEBHOOK_SECRET: str = ""  # set in Razorpay Dashboard -> Webhooks

    # WhatsApp (Meta Cloud API / BSP)
    WHATSAPP_API_TOKEN: str = ""
    WHATSAPP_PHONE_NUMBER_ID: str = ""
    WHATSAPP_API_BASE_URL: str = "https://graph.facebook.com/v20.0"

    # File storage
    AWS_ACCESS_KEY_ID: str = ""
    AWS_SECRET_ACCESS_KEY: str = ""
    AWS_REGION: str = "ap-south-1"
    S3_BUCKET_NAME: str = "smart-commerce-media"
    MEDIA_ROOT: str = "./media"       # local dev fallback when AWS isn't configured
    MEDIA_URL_PREFIX: str = "/media"  # must match the static mount in main.py
    MAX_IMAGE_UPLOAD_MB: int = 8
    MAX_AUDIO_UPLOAD_MB: int = 15

    # CORS
    ALLOWED_ORIGINS: list[str] = ["*"]

    @model_validator(mode="after")
    def _require_real_secret_outside_debug(self):
        # Anyone who knows the signing key can mint a token for any user,
        # so never run a non-debug server on the placeholder or a short key.
        if not self.DEBUG and (
            self.JWT_SECRET_KEY == _DEFAULT_JWT_SECRET or len(self.JWT_SECRET_KEY) < 32
        ):
            raise ValueError(
                "JWT_SECRET_KEY must be set to a random value of at least 32 characters "
                "(e.g. python -c \"import secrets; print(secrets.token_urlsafe(48))\")"
            )
        return self

    def admin_phone_set(self) -> set[str]:
        """ADMIN_PHONES as normalized numbers (same format as stored users)."""
        from app.utils.validators import normalize_phone, is_valid_phone
        numbers = (normalize_phone(p) for p in self.ADMIN_PHONES.split(",") if p.strip())
        return {n for n in numbers if is_valid_phone(n)}

    def bedrock_base_url(self) -> str:
        return self.BEDROCK_BASE_URL or f"https://bedrock-mantle.{self.AWS_REGION}.api.aws/v1"


settings = Settings()
