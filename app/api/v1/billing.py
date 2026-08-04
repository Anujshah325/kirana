import uuid
from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession
from app.api.deps import get_db, get_current_seller
from app.models.user import User
from app.models.payment import Payment, PaymentMethod, PaymentStatus
from app.services.billing_service import finalize_bill_and_deduct_stock
from app.services.notification_service import send_push_notification
from app.services.authorization import get_owned_order

router = APIRouter()


@router.post("/{order_id}/send-invoice")
async def send_invoice(order_id: uuid.UUID, seller: User = Depends(get_current_seller), db: AsyncSession = Depends(get_db)):
    """Sends the final bill to the buyer and, in the same transaction,
    deducts stock for every item marked Available."""
    order = await get_owned_order(db, order_id, seller.id)

    total = await finalize_bill_and_deduct_stock(db, order)

    payment = Payment(order_id=order.id, amount=total, method=PaymentMethod.ONLINE, status=PaymentStatus.PENDING)
    db.add(payment)
    await db.commit()

    buyer = await db.get(User, order.buyer_id)
    if buyer:
        await send_push_notification(
            device_token=buyer.device_token,
            title="Your bill is ready",
            body=f"Total: Rs. {total:.2f} — tap to pay",
            data={"order_id": str(order.id), "type": "invoice_ready"},
        )

    return {"order_id": str(order.id), "total_amount": total}
