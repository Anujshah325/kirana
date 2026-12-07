from app.utils.time import utcnow
import uuid
import enum
from datetime import datetime
from pydantic import BaseModel, Field
from beanie import Document


class OrderStatus(str, enum.Enum):
    PENDING = "pending"          # placed by buyer, awaiting seller action
    FULFILLING = "fulfilling"    # seller working through the Bucket System
    BILLED = "billed"            # invoice sent, stock deducted
    PAID = "paid"
    CANCELLED = "cancelled"


class OrderItemStatus(str, enum.Enum):
    REQUESTED = "requested"
    AVAILABLE = "available"
    NOT_AVAILABLE = "not_available"


class OrderSource(str, enum.Enum):
    CATALOG = "catalog"
    TEXT = "text"
    VOICE = "voice"


class OrderItem(BaseModel):
    """One line of an order embedded directly inside Order.items."""

    id: uuid.UUID = Field(default_factory=uuid.uuid4)
    order_id: uuid.UUID
    product_id: uuid.UUID | None = None
    requested_name: str  # raw text/voice request
    quantity: int = 1
    unit_price: float | None = None
    status: OrderItemStatus = OrderItemStatus.REQUESTED


class Order(Document):
    """Modules 4 & 5: a buyer's in-store order and its fulfillment state."""

    id: uuid.UUID = Field(default_factory=uuid.uuid4)
    buyer_id: uuid.UUID
    shop_id: uuid.UUID
    status: OrderStatus = OrderStatus.PENDING
    source: OrderSource = OrderSource.CATALOG
    total_amount: float | None = None
    buyer_name: str | None = None
    buyer_phone: str | None = None
    items: list[OrderItem] = Field(default_factory=list)
    # Voice orders: what the speech model heard, and the AICall that parsed it.
    transcript: str | None = None
    ai_call_id: uuid.UUID | None = None
    created_at: datetime = Field(default_factory=utcnow)

    class Settings:
        name = "orders"
        indexes = ["shop_id", "buyer_id"]
