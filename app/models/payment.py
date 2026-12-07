from app.utils.time import utcnow
import uuid
import enum
from datetime import datetime
from pydantic import Field
from beanie import Document


class PaymentMethod(str, enum.Enum):
    ONLINE = "online"
    CASH = "cash"


class PaymentStatus(str, enum.Enum):
    PENDING = "pending"
    PAID = "paid"
    FAILED = "failed"


class Payment(Document):
    """Module 6: Settlement. One-to-one with an Order."""

    id: uuid.UUID = Field(default_factory=uuid.uuid4)
    order_id: uuid.UUID
    amount: float
    method: PaymentMethod
    status: PaymentStatus = PaymentStatus.PENDING
    gateway_txn_id: str | None = None
    paid_at: datetime | None = None
    created_at: datetime = Field(default_factory=utcnow)

    class Settings:
        name = "payments"
        indexes = ["order_id"]
