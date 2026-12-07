import uuid
from fastapi import APIRouter, Depends
from app.api.deps import get_current_seller
from app.models.user import User
from app.models.payment import Payment, PaymentMethod, PaymentStatus
from app.services.billing_service import finalize_bill_and_deduct_stock
from app.services.notification_service import send_push_notification
from app.services.authorization import get_owned_order

router = APIRouter()


@router.post("/{order_id}/send-invoice")
async def send_invoice(order_id: uuid.UUID, seller: User = Depends(get_current_seller)):
    """Sends the final bill to the buyer and deducts stock (once — a
    second call on a billed order is rejected)."""
    order = await get_owned_order(None, order_id, seller.id)

    total = await finalize_bill_and_deduct_stock(None, order)

    payment = await Payment.find_one(Payment.order_id == order.id)
    if payment is None:
        payment = Payment(order_id=order.id, amount=total, method=PaymentMethod.ONLINE, status=PaymentStatus.PENDING)
        await payment.insert()

    buyer = await User.find_one(User.id == order.buyer_id)
    if buyer:
        await send_push_notification(
            device_token=buyer.device_token,
            title="Your bill is ready",
            body=f"Total: Rs. {total:.2f} — tap to pay",
            data={"order_id": str(order.id), "type": "invoice_ready"},
        )

    return {"order_id": str(order.id), "total_amount": total}
