import base64
import json
import re
from openai import AsyncOpenAI
from app.core.config import settings

# NVIDIA NIM client factory — created lazily so that settings.NVIDIA_API_KEY is
# read at call time, not at module import time.
_client: AsyncOpenAI | None = None


def get_client() -> AsyncOpenAI:
    global _client
    if _client is None or _client.api_key != settings.NVIDIA_API_KEY:
        _client = AsyncOpenAI(
            base_url="https://integrate.api.nvidia.com/v1",
            api_key=settings.NVIDIA_API_KEY,
        )
    return _client

EXTRACTION_PROMPT = """Analyze this product package photo for a retail inventory catalog.
Extract the brand name, product name, and net weight/volume if visible.
Do not decline or respond with conversational text.
Respond ONLY with a valid JSON object without any additional words or commentary:
{"brand_name": "string or null", "product_name": "string", "net_weight": "string or null", "confidence": number}"""

BANNER_EXTRACTION_PROMPT = """Analyze this photo of a physical shop banner, storefront signboard, or merchant business card in India.
Extract the shop name, physical address or location, contact phone number, and GST number (GSTIN).
Do not decline or apologize, extract whatever text and details are visible in the image attachment.
Respond ONLY with a valid JSON object without any additional words, introduction, or commentary:
{"shop_name": "string or null", "address": "string or null", "phone_number": "string or null", "gst_number": "string or null", "confidence": number}"""


def _parse_json(text: str) -> dict:
    """Robustly extract JSON from model output that may have surrounding text."""
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
    if match:
        return json.loads(match.group(1))
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if match:
        return json.loads(match.group(0))
    raise ValueError(f"No valid JSON found in model response: {text!r}")


def _prepare_image_payload(image_bytes: bytes, max_size: tuple[int, int] = (1280, 1280)) -> tuple[str, str]:
    """Resizes and compresses image bytes using Pillow to avoid API payload size errors on high-res photos."""
    try:
        from PIL import Image
        import io
        img = Image.open(io.BytesIO(image_bytes))
        if img.mode not in ("RGB", "L"):
            img = img.convert("RGB")
        img.thumbnail(max_size, Image.Resizing.LANCZOS)
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=85)
        return base64.b64encode(buf.getvalue()).decode("utf-8"), "image/jpeg"
    except Exception:
        return base64.b64encode(image_bytes).decode("utf-8"), "image/jpeg"


async def extract_product_label(image_bytes: bytes, media_type: str = "image/jpeg") -> dict:
    """Module 2 - Proactive & Just-in-Time Cataloging: uses NVIDIA NIM
    to read a product package photo into structured fields."""
    try:
        image_b64, opt_media = _prepare_image_payload(image_bytes)
        response = await get_client().chat.completions.create(
            model=settings.NVIDIA_VISION_MODEL,
            max_tokens=300,
            temperature=0.1,
            messages=[
                {
                    "role": "user",
                    "content": [
                        {"type": "image_url", "image_url": {"url": f"data:{opt_media};base64,{image_b64}"}},
                        {"type": "text", "text": EXTRACTION_PROMPT},
                    ],
                }
            ],
        )
        return _parse_json(response.choices[0].message.content)
    except Exception as exc:
        print(f"Product vision AI exception: {exc}")
        return {"brand_name": None, "product_name": "Unnamed Product", "net_weight": None, "confidence": 0}


async def extract_shop_banner(image_bytes: bytes, media_type: str = "image/jpeg") -> dict:
    """Module 1 Extension: uses NVIDIA NIM (meta/llama-3.2-11b-vision-instruct) to read a physical
    shop banner photo into structured lead/prospect fields during field sales onboarding."""
    try:
        image_b64, opt_media = _prepare_image_payload(image_bytes)
        response = await get_client().chat.completions.create(
            model=settings.NVIDIA_VISION_MODEL,
            max_tokens=350,
            temperature=0.1,
            messages=[
                {
                    "role": "system",
                    "content": "You are a multimodal AI vision analyst specialized in reading Indian store banners, signboards, and business cards into structured JSON data."
                },
                {
                    "role": "user",
                    "content": [
                        {"type": "image_url", "image_url": {"url": f"data:{opt_media};base64,{image_b64}"}},
                        {"type": "text", "text": BANNER_EXTRACTION_PROMPT},
                    ],
                }
            ],
        )
        data = _parse_json(response.choices[0].message.content)
        for key, val in data.items():
            if isinstance(val, str) and val.strip().lower() in ("null", "none", "not visible", "n/a", ""):
                data[key] = None
        return data
    except Exception as exc:
        print(f"Shop banner vision AI exception: {exc}")
        return {"shop_name": None, "address": None, "phone_number": None, "gst_number": None, "confidence": 0}

