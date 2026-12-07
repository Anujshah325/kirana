import json
import uuid
from fastapi import APIRouter, Depends, HTTPException, Request
from app.api.deps import get_current_seller, get_current_buyer
from app.models.user import User
from app.models.order import Order
from app.models.payment import Payment, PaymentMethod, PaymentStatus
from app.schemas.payment import PaymentRead, RazorpayOrderResponse
from app.services.payment_service import (
    create_razorpay_order, mark_cash_paid, mark_payment_paid, verify_webhook_signature,
)
from app.services.authorization import get_owned_order
from app.core.config import settings

router = APIRouter()


@router.post("/{order_id}/online", response_model=RazorpayOrderResponse)
async def initiate_online_payment(order_id: uuid.UUID, buyer: User = Depends(get_current_buyer)):
    order = await Order.find_one(Order.id == order_id)
    if not order or order.buyer_id != buyer.id:
        # Only the buyer who placed the order may pay for it.
        raise HTTPException(status_code=404, detail="No pending bill for this order")

    payment = await Payment.find_one(Payment.order_id == order_id)
    if not payment:
        raise HTTPException(status_code=404, detail="No pending bill for this order")
    if payment.status == PaymentStatus.PAID:
        raise HTTPException(status_code=400, detail="This bill has already been paid")

    razorpay_order = create_razorpay_order(float(payment.amount))
    payment.gateway_txn_id = razorpay_order["id"]
    await payment.save()

    return RazorpayOrderResponse(
        razorpay_order_id=razorpay_order["id"],
        amount=razorpay_order["amount"],
        key_id=settings.RAZORPAY_KEY_ID,
    )


@router.post("/{order_id}/cash", response_model=PaymentRead)
async def mark_paid_cash(order_id: uuid.UUID, seller: User = Depends(get_current_seller)):
    """Seller taps 'Mark Paid via Cash'."""
    await get_owned_order(None, order_id, seller.id)

    payment = await Payment.find_one(Payment.order_id == order_id)
    if not payment:
        raise HTTPException(status_code=404, detail="No pending bill for this order")
    return await mark_cash_paid(None, payment)


@router.post("/webhook/razorpay")
async def razorpay_webhook(request: Request):
    """Register this URL in the Razorpay dashboard (events: payment.captured,
    order.paid) and put the webhook secret in RAZORPAY_WEBHOOK_SECRET.

    The signature is an HMAC of the *raw* body, so the body must be
    verified before it's parsed."""
    raw_body = await request.body()
    signature = request.headers.get("X-Razorpay-Signature", "")
    if not verify_webhook_signature(raw_body, signature):
        raise HTTPException(status_code=400, detail="Invalid signature")

    try:
        event = json.loads(raw_body)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid JSON")

    if event.get("event") not in ("payment.captured", "order.paid"):
        return {"status": "ignored"}

    entity = event.get("payload", {}).get("payment", {}).get("entity", {})
    razorpay_order_id = entity.get("order_id")
    if not razorpay_order_id:
        return {"status": "ignored"}

    payment = await Payment.find_one(Payment.gateway_txn_id == razorpay_order_id)
    if payment:
        # Idempotent: Razorpay retries webhooks, and both events may arrive.
        await mark_payment_paid(payment, PaymentMethod.ONLINE)
    return {"status": "ok"}
