import uuid
from fastapi import APIRouter, Depends, HTTPException
from app.api.deps import get_current_seller, get_current_buyer
from app.models.user import User
from app.models.payment import Payment, PaymentStatus
from app.schemas.payment import PaymentRead, RazorpayOrderResponse
from app.services.payment_service import create_razorpay_order, mark_cash_paid, verify_razorpay_signature, record_income_for_payment
from app.services.authorization import get_owned_order
from app.core.config import settings

router = APIRouter()


@router.post("/{order_id}/online", response_model=RazorpayOrderResponse)
async def initiate_online_payment(order_id: uuid.UUID, buyer: User = Depends(get_current_buyer)):
    payment = await Payment.find_one(Payment.order_id == order_id)
    if not payment:
        raise HTTPException(status_code=404, detail="No pending bill for this order")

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
async def razorpay_webhook(payload: dict):
    """Register this URL in the Razorpay dashboard."""
    entity = payload.get("payload", {}).get("payment", {}).get("entity", {})
    order_id, payment_id = entity.get("order_id"), entity.get("id")
    signature = payload.get("razorpay_signature", "")

    if not verify_razorpay_signature(order_id, payment_id, signature):
        raise HTTPException(status_code=400, detail="Invalid signature")

    payment = await Payment.find_one(Payment.gateway_txn_id == order_id)
    if payment:
        payment.status = PaymentStatus.PAID
        await payment.save()
        await record_income_for_payment(None, payment)
    return {"status": "ok"}
