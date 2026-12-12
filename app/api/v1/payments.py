import json
import uuid
from fastapi import APIRouter, Depends, HTTPException, Request
from app.api.deps import get_current_seller, get_current_buyer
from app.models.user import User
from beanie.operators import Set
from app.models.order import Order, OrderStatus
from app.models.payment import Payment, PaymentMethod, PaymentStatus
from app.schemas.payment import CheckoutConfirm, PaymentRead, RazorpayOrderResponse
from app.services.payment_service import (
    create_razorpay_order, mark_cash_paid, mark_payment_paid, to_paise,
    verify_checkout_signature, verify_webhook_signature,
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
    if order.status != OrderStatus.BILLED:
        raise HTTPException(status_code=400, detail=f"This order is {order.status.value} and can't be paid now")

    if payment.gateway_txn_id:
        # Reuse the Razorpay order from an earlier attempt. Creating a new
        # one each time would overwrite the stored id, and a payment that
        # did go through on the earlier attempt (buyer closed the window
        # before it confirmed) would then match nothing and be lost.
        return RazorpayOrderResponse(
            razorpay_order_id=payment.gateway_txn_id,
            amount=to_paise(float(payment.amount)),
            key_id=settings.RAZORPAY_KEY_ID,
        )

    razorpay_order = create_razorpay_order(float(payment.amount), receipt=str(order.id))
    # Set only if still unset: of two simultaneous taps, both return the
    # same Razorpay order.
    await Payment.find_one(Payment.id == payment.id, Payment.gateway_txn_id == None).update(  # noqa: E711
        Set({Payment.gateway_txn_id: razorpay_order["id"]})
    )
    stored = await Payment.find_one(Payment.id == payment.id)

    return RazorpayOrderResponse(
        razorpay_order_id=stored.gateway_txn_id,
        amount=to_paise(float(payment.amount)),
        key_id=settings.RAZORPAY_KEY_ID,
    )


@router.post("/{order_id}/online/confirm", response_model=PaymentRead)
async def confirm_online_payment(order_id: uuid.UUID, payload: CheckoutConfirm,
                                 buyer: User = Depends(get_current_buyer)):
    """Called by the buyer app right after Razorpay Checkout succeeds.
    The signature proves the payment is real, so the bill is marked paid
    immediately instead of waiting for the webhook (which may be slow, or
    not set up). Safe to combine with the webhook: whichever arrives
    first marks it paid, the other is a no-op."""
    order = await Order.find_one(Order.id == order_id)
    if not order or order.buyer_id != buyer.id:
        raise HTTPException(status_code=404, detail="No pending bill for this order")
    payment = await Payment.find_one(Payment.order_id == order_id)
    if not payment or payment.gateway_txn_id != payload.razorpay_order_id:
        raise HTTPException(status_code=404, detail="No pending bill for this order")
    if not verify_checkout_signature(payload.razorpay_order_id, payload.razorpay_payment_id,
                                     payload.razorpay_signature):
        raise HTTPException(status_code=400, detail="Payment could not be verified")

    await mark_payment_paid(payment, PaymentMethod.ONLINE)  # None if already paid: fine
    return await Payment.find_one(Payment.id == payment.id)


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
