from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # App
    APP_NAME: str = "Priceback"
    DEBUG: bool = False
    API_V1_PREFIX: str = "/api/v1"

    # Database (MongoDB)
    MONGODB_URL: str = "mongodb://localhost:27017"
    DATABASE_NAME: str = "smart_commerce"


    # JWT
    JWT_SECRET_KEY: str = "change-me-in-production"
    JWT_ALGORITHM: str = "HS256"
    JWT_EXPIRE_MINUTES: int = 60 * 24 * 7  # 7 days

    # OTP
    OTP_EXPIRE_SECONDS: int = 300
    OTP_LENGTH: int = 6

    # AI services (NVIDIA NIM — all three models share one API key)
    NVIDIA_API_KEY: str = ""
    NVIDIA_VISION_MODEL: str = "meta/llama-3.2-11b-vision-instruct"  # product label + bill OCR
    NVIDIA_LLM_MODEL: str = "meta/llama-3.1-8b-instruct"   # NLU: order + voice-log parsing
    NVIDIA_TRANSCRIBE_MODEL: str = "openai/whisper-large-v3"  # speech-to-text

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

    # CORS
    ALLOWED_ORIGINS: list[str] = ["*"]


settings = Settings()
