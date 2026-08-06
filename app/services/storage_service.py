import os
import uuid
from datetime import datetime
from app.core.config import settings
from app.core.logging_config import get_logger

logger = get_logger(__name__)

try:
    import boto3
    from botocore.exceptions import BotoCoreError, ClientError
    _boto3_available = True
except ImportError:
    _boto3_available = False


# ---------------------------------------------------------------------------
# S3 folder layout inside the `priceback-data` bucket
#
#   images/
#       products/  YYYY/MM/DD/<uuid>.jpg   ← product catalog photos
#       banners/   YYYY/MM/DD/<uuid>.jpg   ← shop storefront banners
#       qrs/       YYYY/MM/DD/<uuid>.jpg   ← UPI / GPay QR codes
#   audio/
#                  YYYY/MM/DD/<uuid>.wav   ← voice order / voice-log clips
# ---------------------------------------------------------------------------


def _is_s3_configured() -> bool:
    return bool(
        settings.AWS_ACCESS_KEY_ID
        and settings.AWS_SECRET_ACCESS_KEY
        and settings.S3_BUCKET_NAME
    )


def _s3_client():
    return boto3.client(
        "s3",
        aws_access_key_id=settings.AWS_ACCESS_KEY_ID,
        aws_secret_access_key=settings.AWS_SECRET_ACCESS_KEY,
        region_name=settings.AWS_REGION,
    )


def _s3_url(key: str) -> str:
    return (
        f"https://{settings.S3_BUCKET_NAME}"
        f".s3.{settings.AWS_REGION}.amazonaws.com/{key}"
    )


def _local_fallback(key: str, data: bytes, label: str) -> str:
    """Save *data* under MEDIA_ROOT and return the local URL."""
    local_path = os.path.join(settings.MEDIA_ROOT, key)
    os.makedirs(os.path.dirname(local_path), exist_ok=True)
    with open(local_path, "wb") as f:
        f.write(data)
    logger.info("AWS not configured -- saved %s locally: %s", label, local_path)
    return f"{settings.MEDIA_URL_PREFIX}/{key}"


# ---------------------------------------------------------------------------
# Image uploads
# ---------------------------------------------------------------------------

async def upload_product_image(image_bytes: bytes, content_type: str = "image/jpeg") -> str:
    """Stores a product photo and returns a publicly-reachable URL.

    S3 key: ``images/products/YYYY/MM/DD/<uuid>.<ext>``
    """
    ext = "jpg" if "jpeg" in content_type else content_type.split("/")[-1]
    key = f"images/products/{datetime.utcnow():%Y/%m/%d}/{uuid.uuid4()}.{ext}"

    if _is_s3_configured() and _boto3_available:
        try:
            _s3_client().put_object(
                Bucket=settings.S3_BUCKET_NAME,
                Key=key,
                Body=image_bytes,
                ContentType=content_type,
            )
            return _s3_url(key)
        except (BotoCoreError, ClientError) as exc:
            logger.error("S3 upload failed, falling back to local storage: %s", exc)

    return _local_fallback(key, image_bytes, "product image")


async def upload_banner_image(image_bytes: bytes, content_type: str = "image/jpeg") -> str:
    """Stores a merchant storefront banner and returns a publicly-reachable URL.

    S3 key: ``images/banners/YYYY/MM/DD/<uuid>.<ext>``
    """
    ext = "jpg" if "jpeg" in content_type else content_type.split("/")[-1]
    key = f"images/banners/{datetime.utcnow():%Y/%m/%d}/{uuid.uuid4()}.{ext}"

    if _is_s3_configured() and _boto3_available:
        try:
            _s3_client().put_object(
                Bucket=settings.S3_BUCKET_NAME,
                Key=key,
                Body=image_bytes,
                ContentType=content_type,
            )
            return _s3_url(key)
        except (BotoCoreError, ClientError) as exc:
            logger.error("S3 upload failed, falling back to local storage: %s", exc)

    return _local_fallback(key, image_bytes, "banner image")


async def upload_payment_qr_image(image_bytes: bytes, content_type: str = "image/jpeg") -> str:
    """Stores a seller payment QR code sticker and returns a publicly-reachable URL.

    S3 key: ``images/qrs/YYYY/MM/DD/<uuid>.<ext>``
    """
    ext = "jpg" if "jpeg" in content_type else content_type.split("/")[-1]
    key = f"images/qrs/{datetime.utcnow():%Y/%m/%d}/{uuid.uuid4()}.{ext}"

    if _is_s3_configured() and _boto3_available:
        try:
            _s3_client().put_object(
                Bucket=settings.S3_BUCKET_NAME,
                Key=key,
                Body=image_bytes,
                ContentType=content_type,
            )
            return _s3_url(key)
        except (BotoCoreError, ClientError) as exc:
            logger.error("S3 upload failed, falling back to local storage: %s", exc)

    return _local_fallback(key, image_bytes, "payment QR image")


# ---------------------------------------------------------------------------
# Audio uploads
# ---------------------------------------------------------------------------

async def upload_audio(audio_bytes: bytes, filename: str = "audio.wav") -> str:
    """Stores a voice clip before transcription and returns its URL.

    The original file extension is preserved so the stored file can be
    replayed or re-transcribed later.

    S3 key: ``audio/YYYY/MM/DD/<uuid>.<ext>``
    """
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else "wav"
    content_type_map = {
        "wav": "audio/wav",
        "mp3": "audio/mpeg",
        "m4a": "audio/mp4",
        "webm": "audio/webm",
        "ogg": "audio/ogg",
    }
    content_type = content_type_map.get(ext, "audio/octet-stream")
    key = f"audio/{datetime.utcnow():%Y/%m/%d}/{uuid.uuid4()}.{ext}"

    if _is_s3_configured() and _boto3_available:
        try:
            _s3_client().put_object(
                Bucket=settings.S3_BUCKET_NAME,
                Key=key,
                Body=audio_bytes,
                ContentType=content_type,
            )
            logger.info("Audio saved to S3: %s", key)
            return _s3_url(key)
        except (BotoCoreError, ClientError) as exc:
            logger.error("S3 audio upload failed, falling back to local storage: %s", exc)

    return _local_fallback(key, audio_bytes, "audio clip")
