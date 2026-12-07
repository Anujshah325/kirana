import uuid
from pydantic import BaseModel


class VoiceLogResponse(BaseModel):
    """Fallback A: 'Bought vegetables for 120 rupees' -> structured entry."""
    amount: float
    category: str
    description: str
    confidence: float
    ai_call_id: uuid.UUID | None = None


class BillOCRLineItem(BaseModel):
    item_name: str
    quantity: float | None = None
    amount: float


class BillOCRResponse(BaseModel):
    """Fallback B: handwritten paper bill -> parsed line items,
    pending buyer verification before being committed to the ledger."""
    line_items: list[BillOCRLineItem]
    total_amount: float
    raw_text: str
    ai_call_id: uuid.UUID | None = None
