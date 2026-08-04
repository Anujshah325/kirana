from datetime import datetime
import razorpay
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.config import settings
from app.models.payment import Payment, PaymentMethod, PaymentStatus
from app.models.order import Order, OrderStatus
from app.models.shop import Shop
from app.models.ledger import LedgerEntry, LedgerType, LedgerSource

_client = razorpay.Client(auth=(settings.RAZORPAY_KEY_ID, settings.RAZORPAY_KEY_SECRET))


def create_razorpay_order(amount_rupees: float) -> dict:
    return _client.order.create({
        "amount": int(amount_rupees * 100),  # Razorpay expects paise
        "currency": "INR",
        "payment_capture": 1,
    })


async def record_income_for_payment(db: AsyncSession, payment: Payment) -> None:
    """Credits the seller's Sales Track. Call this the moment a payment
    actually completes (cash marked paid, or the Razorpay webhook
    confirms online payment) — not when the invoice is sent, since a
    sent invoice isn't necessarily a completed sale yet."""
    order = await db.get(Order, payment.order_id)
    if not order:
        return
    shop = await db.get(Shop, order.shop_id)
    if not shop:
        return
    order.status = OrderStatus.PAID
    db.add(LedgerEntry(
        user_id=shop.owner_id,
        order_id=order.id,
        type=LedgerType.INCOME,
        source=LedgerSource.ORDER,
        amount=payment.amount,
        description=f"Order #{str(order.id)[:8]}",
    ))
    await db.commit()


async def mark_cash_paid(db: AsyncSession, payment: Payment) -> Payment:
    payment.method = PaymentMethod.CASH
    payment.status = PaymentStatus.PAID
    payment.paid_at = datetime.utcnow()
    await db.commit()
    await db.refresh(payment)
    await record_income_for_payment(db, payment)
    return payment


def verify_razorpay_signature(order_id: str, payment_id: str, signature: str) -> bool:
    try:
        _client.utility.verify_payment_signature({
            "razorpay_order_id": order_id,
            "razorpay_payment_id": payment_id,
            "razorpay_signature": signature,
        })
        return True
    except razorpay.errors.SignatureVerificationError:
        return False
