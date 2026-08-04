import uuid
from pydantic import BaseModel, ConfigDict
from app.models.payment import PaymentMethod, PaymentStatus


class PaymentInitiate(BaseModel):
    order_id: uuid.UUID


class PaymentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    order_id: uuid.UUID
    amount: float
    method: PaymentMethod
    status: PaymentStatus
    gateway_txn_id: str | None


class RazorpayOrderResponse(BaseModel):
    razorpay_order_id: str
    amount: int
    currency: str = "INR"
    key_id: str
