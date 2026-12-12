import uuid
from pydantic import BaseModel, ConfigDict, Field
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


class CheckoutConfirm(BaseModel):
    """What Razorpay Checkout's success handler receives."""
    razorpay_order_id: str = Field(min_length=1, max_length=100)
    razorpay_payment_id: str = Field(min_length=1, max_length=100)
    razorpay_signature: str = Field(min_length=1, max_length=200)


class RazorpayOrderResponse(BaseModel):
    razorpay_order_id: str
    amount: int
    currency: str = "INR"
    key_id: str
