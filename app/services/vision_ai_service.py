import base64

from app.ai import schemas
from app.ai.prompts import load_prompt
from app.ai.structured import bytes_ref, complete_json
from app.core.config import settings
from app.core.logging_config import get_logger

logger = get_logger(__name__)

_VISION_TIMEOUT = 30.0


_EMPTY_VALUES = ("null", "none", "not visible", "n/a", "unknown", "")


def _normalise(data, keys: tuple[str, ...]) -> dict:
    """Always returns every expected key: strings (or None for blanks /
    "null"-ish placeholders) plus a 0-1 float confidence."""
    data = data if isinstance(data, dict) else {}
    out = {}
    for key in keys:
        val = data.get(key)
        if val is None or isinstance(val, (dict, list)):
            out[key] = None
            continue
        val = str(val).strip()
        out[key] = None if val.lower() in _EMPTY_VALUES else val[:200]
    try:
        out["confidence"] = min(max(float(data.get("confidence") or 0), 0.0), 1.0)
    except (TypeError, ValueError):
        out["confidence"] = 0.0
    return out


def _prepare_image_payload(image_bytes: bytes, media_type: str = "image/jpeg",
                           max_size: tuple[int, int] = (1280, 1280)) -> tuple[str, str]:
    """Resizes and compresses image bytes using Pillow to avoid API payload size errors on high-res photos."""
    try:
        from PIL import Image
        import io
        img = Image.open(io.BytesIO(image_bytes))
        if img.mode not in ("RGB", "L"):
            img = img.convert("RGB")
        img.thumbnail(max_size, Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=85)
        return base64.b64encode(buf.getvalue()).decode("utf-8"), "image/jpeg"
    except Exception as exc:
        logger.warning("Image resize failed, sending original: %s", exc)
        return base64.b64encode(image_bytes).decode("utf-8"), media_type


def _image_message(prompt_text: str, image_b64: str, media_type: str, system: str | None = None) -> list[dict]:
    messages = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({
        "role": "user",
        "content": [
            {"type": "image_url", "image_url": {"url": f"data:{media_type};base64,{image_b64}"}},
            {"type": "text", "text": prompt_text},
        ],
    })
    return messages


async def extract_product_label(image_bytes: bytes, media_type: str = "image/jpeg") -> dict:
    """Module 2 - Proactive & Just-in-Time Cataloging: uses the Bedrock vision model (VISION_MODEL)
    to read a product package photo into structured fields."""
    prompt = load_prompt("label")
    image_b64, opt_media = _prepare_image_payload(image_bytes, media_type)
    result = await complete_json(
        feature="label_scan",
        prompt=prompt,
        messages=_image_message(prompt.text, image_b64, opt_media),
        schema=schemas.LabelOut,
        model=settings.VISION_MODEL,
        max_tokens=300,
        timeout=_VISION_TIMEOUT,
        temperature=0.1,
        fail_message="Couldn't read the product photo right now — please try again or enter details manually",
        input_ref=bytes_ref(image_bytes, media_type=media_type),
    )
    out = _normalise(result.model_dump(), ("brand_name", "product_name", "net_weight"))
    out["product_name"] = out["product_name"] or ""  # seller fills it in
    return out


async def extract_shop_banner(image_bytes: bytes, media_type: str = "image/jpeg") -> dict:
    """Module 1 Extension: uses the Bedrock vision model (VISION_MODEL) to read a physical
    shop banner photo into structured lead/prospect fields during field sales onboarding."""
    prompt = load_prompt("banner")
    system = load_prompt("banner_system").text
    image_b64, opt_media = _prepare_image_payload(image_bytes, media_type)
    result = await complete_json(
        feature="banner_scan",
        prompt=prompt,
        messages=_image_message(prompt.text, image_b64, opt_media, system=system),
        schema=schemas.ShopDetailsOut,
        model=settings.VISION_MODEL,
        max_tokens=350,
        timeout=_VISION_TIMEOUT,
        temperature=0.1,
        fail_message="Couldn't read the signboard right now — please try again or enter details manually",
        input_ref=bytes_ref(image_bytes, media_type=media_type),
    )
    return _normalise(result.model_dump(), ("shop_name", "address", "phone_number", "gst_number"))
