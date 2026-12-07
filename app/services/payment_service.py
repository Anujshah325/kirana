from decimal import Decimal, ROUND_HALF_UP
import razorpay
from beanie.operators import Set
from app.core.config import settings
from app.core.exceptions import AppException
from app.models.payment import Payment, PaymentMethod, PaymentStatus
from app.models.order import Order, OrderStatus
from app.models.shop import Shop
from app.models.ledger import LedgerEntry, LedgerType, LedgerSource
from app.utils.time import utcnow

_client = razorpay.Client(auth=(settings.RAZORPAY_KEY_ID, settings.RAZORPAY_KEY_SECRET))


def to_paise(amount_rupees: float) -> int:
    # int(19.99 * 100) == 1998 — round properly instead of truncating.
    return int((Decimal(str(amount_rupees)) * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def create_razorpay_order(amount_rupees: float) -> dict:
    if not settings.RAZORPAY_KEY_ID or not settings.RAZORPAY_KEY_SECRET:
        raise AppException(503, "Online payments are not configured")
    return _client.order.create({
        "amount": to_paise(amount_rupees),  # Razorpay expects paise
        "currency": "INR",
        "payment_capture": 1,
    })


async def mark_payment_paid(payment: Payment, method: PaymentMethod) -> Payment | None:
    """Flips a payment to PAID exactly once (atomic status-guarded update)
    and credits the seller's Sales Track. Returns None if it was already
    paid, so repeated taps or webhook retries never double-count income."""
    now = utcnow()
    result = await Payment.find_one(
        Payment.id == payment.id, Payment.status != PaymentStatus.PAID
    ).update(Set({Payment.status: PaymentStatus.PAID, Payment.method: method, Payment.paid_at: now}))
    if not getattr(result, "modified_count", 0):
        return None

    payment.status, payment.method, payment.paid_at = PaymentStatus.PAID, method, now
    await record_income_for_payment(None, payment)
    return payment


async def record_income_for_payment(db, payment: Payment) -> None:
    """Credits the seller's Sales Track and logs the purchase on the
    buyer's Expense Track. Called only from mark_payment_paid, which
    guarantees it runs once per payment."""
    order = await Order.find_one(Order.id == payment.order_id)
    if not order:
        return
    shop = await Shop.find_one(Shop.id == order.shop_id)
    if not shop:
        return
    order.status = OrderStatus.PAID
    await order.save()

    entry = LedgerEntry(
        user_id=shop.owner_id,
        order_id=order.id,
        type=LedgerType.INCOME,
        source=LedgerSource.ORDER,
        amount=payment.amount,
        description=f"Order #{str(order.id)[:8]}",
        counterparty_name=order.buyer_name,
        counterparty_phone=order.buyer_phone,
    )
    await entry.insert()

    # ...and the matching purchase on the buyer's Expense Track.
    await LedgerEntry(
        user_id=order.buyer_id,
        order_id=order.id,
        type=LedgerType.EXPENSE,
        source=LedgerSource.ORDER,
        amount=payment.amount,
        category="shopping",
        description=f"{shop.shop_name} — order #{str(order.id)[:8]}",
        counterparty_name=shop.shop_name,
    ).insert()


async def mark_cash_paid(db, payment: Payment) -> Payment:
    updated = await mark_payment_paid(payment, PaymentMethod.CASH)
    if updated is None:
        raise AppException(400, "This bill has already been paid")
    return updated


def verify_webhook_signature(raw_body: bytes, signature: str) -> bool:
    """Razorpay signs the raw request body with the *webhook secret* and
    sends it in the X-Razorpay-Signature header."""
    if not settings.RAZORPAY_WEBHOOK_SECRET or not signature:
        return False
    try:
        _client.utility.verify_webhook_signature(
            raw_body.decode("utf-8"), signature, settings.RAZORPAY_WEBHOOK_SECRET
        )
        return True
    except razorpay.errors.SignatureVerificationError:
        return False
