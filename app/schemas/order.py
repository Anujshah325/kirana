import uuid
from pydantic import BaseModel, ConfigDict, Field
from app.models.order import OrderStatus, OrderItemStatus, OrderSource

MAX_ITEM_QUANTITY = 10_000
MAX_ORDER_ITEMS = 100
MAX_UNIT_PRICE = 10_000_000  # same cap as a catalog price


class OrderItemCreate(BaseModel):
    # Whitespace-only names ("   ") are rejected, not stored as blank items.
    requested_name: str = Field(min_length=1, max_length=200, pattern=r"\S")
    quantity: int = Field(default=1, gt=0, le=MAX_ITEM_QUANTITY)
    product_id: uuid.UUID | None = None


class OrderCreate(BaseModel):
    shop_id: uuid.UUID
    source: OrderSource = OrderSource.CATALOG
    items: list[OrderItemCreate] = Field(min_length=1, max_length=MAX_ORDER_ITEMS)


class OrderItemRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    requested_name: str
    quantity: int
    unit_price: float | None
    status: OrderItemStatus
    product_id: uuid.UUID | None


class OrderRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    shop_id: uuid.UUID
    buyer_id: uuid.UUID
    buyer_name: str | None = None
    buyer_phone: str | None = None
    status: OrderStatus
    source: OrderSource
    total_amount: float | None
    items: list[OrderItemRead]
    transcript: str | None = None
    ai_call_id: uuid.UUID | None = None


class OrderItemStatusUpdate(BaseModel):
    """The Bucket System: seller marks each item as they physically
    pick it off the shelf."""
    status: OrderItemStatus
    unit_price: float | None = Field(default=None, ge=0, le=MAX_UNIT_PRICE)
    product_id: uuid.UUID | None = None


class OrderListResponse(BaseModel):
    items: list[OrderRead]
    has_more: bool
