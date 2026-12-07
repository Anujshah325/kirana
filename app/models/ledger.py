from app.utils.time import utcnow
import uuid
import enum
from datetime import datetime
from pydantic import Field
from beanie import Document


class LedgerType(str, enum.Enum):
    INCOME = "income"
    EXPENSE = "expense"


class LedgerSource(str, enum.Enum):
    ORDER = "order"
    VOICE_LOG = "voice_log"
    BILL_OCR = "bill_ocr"
    SHADOW_LEDGER = "shadow_ledger"
    MANUAL = "manual"


class LedgerEntry(Document):
    """Module 6: the single collection backing both the Seller's Sales Track
    and the Buyer's Expense Track, disambiguated by `type` + `user_id`."""

    id: uuid.UUID = Field(default_factory=uuid.uuid4)
    user_id: uuid.UUID
    order_id: uuid.UUID | None = None
    type: LedgerType
    source: LedgerSource
    amount: float
    category: str | None = None
    description: str | None = None
    counterparty_name: str | None = None
    counterparty_phone: str | None = None
    transaction_date: datetime = Field(default_factory=utcnow)
    created_at: datetime = Field(default_factory=utcnow)

    class Settings:
        name = "ledger_entries"
        indexes = ["user_id", "order_id"]
