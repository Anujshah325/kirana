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


def _is_s3_configured() -> bool:
    return bool(settings.AWS_ACCESS_KEY_ID and settings.AWS_SECRET_ACCESS_KEY and settings.S3_BUCKET_NAME)


async def upload_product_image(image_bytes: bytes, content_type: str = "image/jpeg") -> str:
    """Stores a product photo and returns a publicly-reachable URL.

    Uses real S3 when AWS credentials are configured (production).
    Falls back to saving under MEDIA_ROOT and serving it via the
    static file mount in main.py when they aren't (local dev) — same
    dev-fallback pattern used for OTP delivery (sms_service.py) and
    push notifications (notification_service.py) elsewhere in this
    app, so cataloging keeps working without an AWS account.
    """
    ext = "jpg" if "jpeg" in content_type else content_type.split("/")[-1]
    filename = f"{datetime.utcnow():%Y/%m/%d}/{uuid.uuid4()}.{ext}"

    if _is_s3_configured() and _boto3_available:
        try:
            client = boto3.client(
                "s3",
                aws_access_key_id=settings.AWS_ACCESS_KEY_ID,
                aws_secret_access_key=settings.AWS_SECRET_ACCESS_KEY,
                region_name=settings.AWS_REGION,
            )
            client.put_object(
                Bucket=settings.S3_BUCKET_NAME,
                Key=filename,
                Body=image_bytes,
                ContentType=content_type,
            )
            return f"https://{settings.S3_BUCKET_NAME}.s3.{settings.AWS_REGION}.amazonaws.com/{filename}"
        except (BotoCoreError, ClientError) as exc:
            logger.error("S3 upload failed, falling back to local storage: %s", exc)

    local_path = os.path.join(settings.MEDIA_ROOT, filename)
    os.makedirs(os.path.dirname(local_path), exist_ok=True)
    with open(local_path, "wb") as f:
        f.write(image_bytes)
    logger.info("AWS not configured -- saved product image locally: %s", local_path)
    return f"{settings.MEDIA_URL_PREFIX}/{filename}"


async def upload_banner_image(image_bytes: bytes, content_type: str = "image/jpeg") -> str:
    """Stores a merchant storefront banner photo and returns a publicly-reachable URL."""
    ext = "jpg" if "jpeg" in content_type else content_type.split("/")[-1]
    filename = f"banners/{datetime.utcnow():%Y/%m/%d}/{uuid.uuid4()}.{ext}"

    if _is_s3_configured() and _boto3_available:
        try:
            client = boto3.client(
                "s3",
                aws_access_key_id=settings.AWS_ACCESS_KEY_ID,
                aws_secret_access_key=settings.AWS_SECRET_ACCESS_KEY,
                region_name=settings.AWS_REGION,
            )
            client.put_object(
                Bucket=settings.S3_BUCKET_NAME,
                Key=filename,
                Body=image_bytes,
                ContentType=content_type,
            )
            return f"https://{settings.S3_BUCKET_NAME}.s3.{settings.AWS_REGION}.amazonaws.com/{filename}"
        except (BotoCoreError, ClientError) as exc:
            logger.error("S3 upload failed, falling back to local storage: %s", exc)

    local_path = os.path.join(settings.MEDIA_ROOT, filename)
    os.makedirs(os.path.dirname(local_path), exist_ok=True)
    with open(local_path, "wb") as f:
        f.write(image_bytes)
    logger.info("AWS not configured -- saved banner image locally: %s", local_path)
    return f"{settings.MEDIA_URL_PREFIX}/{filename}"


async def upload_payment_qr_image(image_bytes: bytes, content_type: str = "image/jpeg") -> str:
    """Stores a seller payment QR code sticker (UPI/GPay/PhonePe) and returns a publicly-reachable URL."""
    ext = "jpg" if "jpeg" in content_type else content_type.split("/")[-1]
    filename = f"qrs/{datetime.utcnow():%Y/%m/%d}/{uuid.uuid4()}.{ext}"

    if _is_s3_configured() and _boto3_available:
        try:
            client = boto3.client(
                "s3",
                aws_access_key_id=settings.AWS_ACCESS_KEY_ID,
                aws_secret_access_key=settings.AWS_SECRET_ACCESS_KEY,
                region_name=settings.AWS_REGION,
            )
            client.put_object(
                Bucket=settings.S3_BUCKET_NAME,
                Key=filename,
                Body=image_bytes,
                ContentType=content_type,
            )
            return f"https://{settings.S3_BUCKET_NAME}.s3.{settings.AWS_REGION}.amazonaws.com/{filename}"
        except (BotoCoreError, ClientError) as exc:
            logger.error("S3 upload failed, falling back to local storage: %s", exc)

    local_path = os.path.join(settings.MEDIA_ROOT, filename)
    os.makedirs(os.path.dirname(local_path), exist_ok=True)
    with open(local_path, "wb") as f:
        f.write(image_bytes)
    logger.info("AWS not configured -- saved payment QR image locally: %s", local_path)
    return f"{settings.MEDIA_URL_PREFIX}/{filename}"

