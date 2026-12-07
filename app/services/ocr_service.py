import base64

from app.ai import schemas
from app.ai.prompts import load_prompt
from app.ai.structured import bytes_ref, complete_json
from app.core.config import settings
from app.core.logging_config import get_logger

logger = get_logger(__name__)


async def parse_bill_image(image_bytes: bytes, media_type: str = "image/jpeg") -> dict:
    """Fallback B: reads a photo of a handwritten pad bill and structures
    it into line items + a total using the vision model on NVIDIA NIM.

    Messy handwriting will still produce errors, so the buyer-
    verification step in the /fallbacks/bill-ocr response is
    mandatory, not optional."""
    prompt = load_prompt("bill")
    image_b64 = base64.b64encode(image_bytes).decode("utf-8")
    result = await complete_json(
        feature="bill_ocr",
        prompt=prompt,
        messages=[{
            "role": "user",
            "content": [
                {"type": "text", "text": prompt.text},
                {"type": "image_url", "image_url": {"url": f"data:{media_type};base64,{image_b64}"}},
            ],
        }],
        schema=schemas.BillOut,
        model=settings.NVIDIA_VISION_MODEL,
        max_tokens=800,
        timeout=30.0,
        fail_message="Couldn't read the bill right now — please try again",
        input_ref=bytes_ref(image_bytes, media_type=media_type),
    )
    data = result.model_dump()

    line_items = []
    for item in data.get("line_items") or []:
        if not isinstance(item, dict) or not item.get("item_name"):
            continue
        try:
            amount = float(item.get("amount") or 0)
            qty = item.get("quantity")
            qty = float(qty) if qty is not None else None
        except (TypeError, ValueError):
            continue
        line_items.append({"item_name": str(item["item_name"]), "quantity": qty, "amount": amount})
    try:
        total = float(data.get("total_amount") or 0)
    except (TypeError, ValueError):
        total = 0.0
    if not total:
        total = sum(i["amount"] for i in line_items)
    return {"line_items": line_items, "total_amount": total, "raw_text": str(data.get("raw_text") or "")}
