import uuid
from pydantic import BaseModel, ConfigDict
from app.models.order import OrderStatus, OrderItemStatus, OrderSource


class OrderItemCreate(BaseModel):
    requested_name: str
    quantity: int = 1
    product_id: uuid.UUID | None = None


class OrderCreate(BaseModel):
    shop_id: uuid.UUID
    source: OrderSource = OrderSource.CATALOG
    items: list[OrderItemCreate]


class VoiceOrderCreate(BaseModel):
    shop_id: uuid.UUID
    audio_url: str  # pre-uploaded audio (S3 URL); swap for base64 if uploading inline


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


class OrderItemStatusUpdate(BaseModel):
    """The Bucket System: seller marks each item as they physically
    pick it off the shelf."""
    status: OrderItemStatus
    unit_price: float | None = None
    product_id: uuid.UUID | None = None


class OrderListResponse(BaseModel):
    items: list[OrderRead]
    has_more: bool
