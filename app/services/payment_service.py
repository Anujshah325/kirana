import hashlib
import hmac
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
from app.core.logging_config import get_logger

logger = get_logger(__name__)

_client = razorpay.Client(auth=(settings.RAZORPAY_KEY_ID, settings.RAZORPAY_KEY_SECRET))


def to_paise(amount_rupees: float) -> int:
    # int(19.99 * 100) == 1998 — round properly instead of truncating.
    return int((Decimal(str(amount_rupees)) * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


MIN_ONLINE_PAISE = 100  # Razorpay rejects orders below Rs. 1


def create_razorpay_order(amount_rupees: float, receipt: str | None = None) -> dict:
    if not settings.RAZORPAY_KEY_ID or not settings.RAZORPAY_KEY_SECRET:
        raise AppException(503, "Online payments are not configured")
    paise = to_paise(amount_rupees)
    if paise < MIN_ONLINE_PAISE:
        raise AppException(400, "Bills under Rs. 1 can't be paid online. Please pay in cash.")
    payload = {"amount": paise, "currency": "INR", "payment_capture": 1}  # Razorpay expects paise
    if receipt:
        payload["receipt"] = receipt[:40]
    try:
        return _client.order.create(payload)
    except Exception as exc:  # noqa: BLE001 -- network errors, Razorpay 4xx/5xx
        logger.warning("Razorpay order creation failed: %s", exc)
        raise AppException(502, "The payment service is not responding. Please try again, or pay in cash.")


def verify_checkout_signature(razorpay_order_id: str, razorpay_payment_id: str, signature: str) -> bool:
    """Checks the signature Razorpay Checkout hands the browser after a
    successful payment (HMAC of "order_id|payment_id" with the key
    secret). Lets the app confirm a payment at once, without waiting
    for (or depending on) the webhook."""
    if not settings.RAZORPAY_KEY_SECRET or not (razorpay_order_id and razorpay_payment_id and signature):
        return False
    expected = hmac.new(
        settings.RAZORPAY_KEY_SECRET.encode(),
        f"{razorpay_order_id}|{razorpay_payment_id}".encode(),
        hashlib.sha256,
    ).hexdigest()
    return hmac.compare_digest(expected, signature)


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
    # Targeted update, not order.save(): saving the whole (possibly
    # stale) document could overwrite fields changed since it was read.
    await Order.find_one(Order.id == order.id).update(Set({Order.status: OrderStatus.PAID}))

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
