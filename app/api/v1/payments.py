import uuid
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.api.deps import get_db, get_current_seller, get_current_buyer
from app.models.user import User
from app.models.payment import Payment, PaymentStatus
from app.schemas.payment import PaymentRead, RazorpayOrderResponse
from app.services.payment_service import create_razorpay_order, mark_cash_paid, verify_razorpay_signature, record_income_for_payment
from app.services.authorization import get_owned_order
from app.core.config import settings

router = APIRouter()


@router.post("/{order_id}/online", response_model=RazorpayOrderResponse)
async def initiate_online_payment(order_id: uuid.UUID, buyer: User = Depends(get_current_buyer), db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Payment).where(Payment.order_id == order_id))
    payment = result.scalar_one_or_none()
    if not payment:
        raise HTTPException(status_code=404, detail="No pending bill for this order")

    razorpay_order = create_razorpay_order(float(payment.amount))
    payment.gateway_txn_id = razorpay_order["id"]
    await db.commit()

    return RazorpayOrderResponse(
        razorpay_order_id=razorpay_order["id"],
        amount=razorpay_order["amount"],
        key_id=settings.RAZORPAY_KEY_ID,
    )


@router.post("/{order_id}/cash", response_model=PaymentRead)
async def mark_paid_cash(order_id: uuid.UUID, seller: User = Depends(get_current_seller), db: AsyncSession = Depends(get_db)):
    """Seller taps 'Mark Paid via Cash'. Self-reported — pair this with
    a buyer-side dispute/confirmation flow before launch."""
    await get_owned_order(db, order_id, seller.id)  # 404s if this isn't the seller's own order

    result = await db.execute(select(Payment).where(Payment.order_id == order_id))
    payment = result.scalar_one_or_none()
    if not payment:
        raise HTTPException(status_code=404, detail="No pending bill for this order")
    return await mark_cash_paid(db, payment)


@router.post("/webhook/razorpay")
async def razorpay_webhook(payload: dict, db: AsyncSession = Depends(get_db)):
    """Register this URL in the Razorpay dashboard."""
    entity = payload.get("payload", {}).get("payment", {}).get("entity", {})
    order_id, payment_id = entity.get("order_id"), entity.get("id")
    signature = payload.get("razorpay_signature", "")

    if not verify_razorpay_signature(order_id, payment_id, signature):
        raise HTTPException(status_code=400, detail="Invalid signature")

    result = await db.execute(select(Payment).where(Payment.gateway_txn_id == order_id))
    payment = result.scalar_one_or_none()
    if payment:
        payment.status = PaymentStatus.PAID
        await db.commit()
        await db.refresh(payment)
        await record_income_for_payment(db, payment)
    return {"status": "ok"}
