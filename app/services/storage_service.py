import asyncio
import io
import os
import uuid
from fastapi import UploadFile
from app.core.config import settings
from app.core.exceptions import AppException
from app.core.logging_config import get_logger
from app.utils.time import utcnow

logger = get_logger(__name__)

try:
    import boto3
    from botocore.exceptions import BotoCoreError, ClientError
    _boto3_available = True
except ImportError:
    _boto3_available = False


# ---------------------------------------------------------------------------
# S3 folder layout inside the bucket
#
#   images/
#       products/  YYYY/MM/DD/<uuid>.jpg   ← product catalog photos
#       banners/   YYYY/MM/DD/<uuid>.jpg   ← shop storefront banners
#       qrs/       YYYY/MM/DD/<uuid>.jpg   ← UPI / GPay QR codes
#   audio/
#                  YYYY/MM/DD/<uuid>.wav   ← voice order / voice-log clips
# ---------------------------------------------------------------------------

# Pillow format name -> (content type, file extension). Only these are
# ever written to storage, so an upload can't smuggle in e.g. an .html
# file that /media would then serve from the API's own origin.
_IMAGE_FORMATS = {
    "JPEG": ("image/jpeg", "jpg"),
    "PNG": ("image/png", "png"),
    "WEBP": ("image/webp", "webp"),
}

_AUDIO_TYPES = {
    "wav": "audio/wav",
    "mp3": "audio/mpeg",
    "m4a": "audio/mp4",
    "webm": "audio/webm",
    "ogg": "audio/ogg",
}


async def _read_limited(upload: UploadFile, max_mb: int) -> bytes:
    max_bytes = max_mb * 1024 * 1024
    data = await upload.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise AppException(413, f"File is larger than the {max_mb} MB limit")
    if not data:
        raise AppException(400, "Uploaded file is empty")
    return data


async def read_image_upload(upload: UploadFile) -> tuple[bytes, str]:
    """Reads an uploaded image, enforcing the size limit and checking the
    bytes really are a JPEG/PNG/WebP (the client-declared content type is
    not trusted). Returns (bytes, verified content type)."""
    data = await _read_limited(upload, settings.MAX_IMAGE_UPLOAD_MB)
    try:
        from PIL import Image
        with Image.open(io.BytesIO(data)) as img:
            fmt = img.format
            img.verify()
    except Exception:
        raise AppException(415, "Unsupported or corrupt image. Use JPEG, PNG or WebP.")
    if fmt not in _IMAGE_FORMATS:
        raise AppException(415, "Unsupported image type. Use JPEG, PNG or WebP.")
    return data, _IMAGE_FORMATS[fmt][0]


async def read_audio_upload(upload: UploadFile) -> tuple[bytes, str]:
    """Reads an uploaded audio clip with a size limit. Returns (bytes,
    safe filename) — the filename's extension tells a speech service the format."""
    data = await _read_limited(upload, settings.MAX_AUDIO_UPLOAD_MB)
    name = upload.filename or "audio.wav"
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else "wav"
    if ext not in _AUDIO_TYPES:
        raise AppException(415, "Unsupported audio type. Use wav, mp3, m4a, webm or ogg.")
    return data, f"audio.{ext}"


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


def _s3_url_prefix() -> str:
    return f"https://{settings.S3_BUCKET_NAME}.s3.{settings.AWS_REGION}.amazonaws.com/"


def _local_fallback(key: str, data: bytes, label: str) -> str:
    """Save *data* under MEDIA_ROOT and return the local URL."""
    local_path = os.path.join(settings.MEDIA_ROOT, key)
    os.makedirs(os.path.dirname(local_path), exist_ok=True)
    with open(local_path, "wb") as f:
        f.write(data)
    logger.info("AWS not configured -- saved %s locally: %s", label, local_path)
    return f"{settings.MEDIA_URL_PREFIX}/{key}"


async def _store(key: str, data: bytes, content_type: str, label: str) -> str:
    if _is_s3_configured() and _boto3_available:
        try:
            # boto3 is blocking — keep it off the event loop.
            await asyncio.to_thread(
                _s3_client().put_object,
                Bucket=settings.S3_BUCKET_NAME,
                Key=key,
                Body=data,
                ContentType=content_type,
            )
            return _s3_url_prefix() + key
        except (BotoCoreError, ClientError) as exc:
            logger.error("S3 upload of %s failed, falling back to local storage: %s", label, exc)
    return await asyncio.to_thread(_local_fallback, key, data, label)


def _image_key(folder: str, content_type: str) -> str:
    ext = next((e for ct, e in _IMAGE_FORMATS.values() if ct == content_type), "jpg")
    return f"images/{folder}/{utcnow():%Y/%m/%d}/{uuid.uuid4()}.{ext}"


# ---------------------------------------------------------------------------
# Image uploads — callers pass bytes/content type from read_image_upload()
# ---------------------------------------------------------------------------

async def upload_product_image(image_bytes: bytes, content_type: str = "image/jpeg") -> str:
    """S3 key: ``images/products/YYYY/MM/DD/<uuid>.<ext>``"""
    return await _store(_image_key("products", content_type), image_bytes, content_type, "product image")


async def upload_banner_image(image_bytes: bytes, content_type: str = "image/jpeg") -> str:
    """S3 key: ``images/banners/YYYY/MM/DD/<uuid>.<ext>``"""
    return await _store(_image_key("banners", content_type), image_bytes, content_type, "banner image")


async def upload_payment_qr_image(image_bytes: bytes, content_type: str = "image/jpeg") -> str:
    """S3 key: ``images/qrs/YYYY/MM/DD/<uuid>.<ext>``"""
    return await _store(_image_key("qrs", content_type), image_bytes, content_type, "payment QR image")


# ---------------------------------------------------------------------------
# Audio uploads
# ---------------------------------------------------------------------------

async def upload_audio(audio_bytes: bytes, filename: str = "audio.wav") -> str:
    """S3 key: ``audio/YYYY/MM/DD/<uuid>.<ext>``"""
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else "wav"
    if ext not in _AUDIO_TYPES:
        ext = "wav"
    key = f"audio/{utcnow():%Y/%m/%d}/{uuid.uuid4()}.{ext}"
    return await _store(key, audio_bytes, _AUDIO_TYPES[ext], "audio clip")
