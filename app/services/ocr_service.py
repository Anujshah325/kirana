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

BILL_PROMPT = """This is a photo of a handwritten shop bill. Read the handwriting and
extract each line item and the total.
Respond with only valid JSON, no other text:
{"raw_text": string, "line_items": [{"item_name": string, "quantity": number or null, "amount": number}], "total_amount": number}
`raw_text` should be your best-effort transcription of everything visible on the bill.
If a total isn't explicitly written, sum the line item amounts instead."""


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


async def parse_bill_image(image_bytes: bytes, media_type: str = "image/jpeg") -> dict:
    """Fallback B: reads a photo of a handwritten pad bill and structures
    it into line items + a total using PaliGemma vision on NVIDIA NIM.

    Messy handwriting will still produce errors, so the buyer-
    verification step in the /fallbacks/bill-ocr response is
    mandatory, not optional."""
    image_b64 = base64.b64encode(image_bytes).decode("utf-8")
    response = await get_client().chat.completions.create(
        model=settings.NVIDIA_VISION_MODEL,
        max_tokens=800,
        messages=[
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": BILL_PROMPT},
                    {"type": "image_url", "image_url": {"url": f"data:{media_type};base64,{image_b64}"}},
                ],
            }
        ],
    )
    return _parse_json(response.choices[0].message.content)
