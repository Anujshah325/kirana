from beanie.operators import In, Set
from app.core.exceptions import AppException
from app.models.order import Order, OrderItemStatus, OrderStatus
from app.services.inventory_service import deduct_stock

BILLABLE_STATUSES = (OrderStatus.PENDING, OrderStatus.FULFILLING)


async def finalize_bill_and_deduct_stock(db, order: Order) -> float:
    """Computes the total from AVAILABLE items only, then deducts stock
    from corresponding products. Only runs once per order: billing an
    already billed/paid/cancelled order would deduct stock twice."""
    if order.status not in BILLABLE_STATUSES:
        raise AppException(400, f"Order is already {order.status.value} and can't be billed again")

    available = [i for i in order.items if i.status == OrderItemStatus.AVAILABLE]
    if not available:
        raise AppException(400, "Mark at least one item as available before sending the bill")
    missing_price = [i.requested_name for i in available if i.unit_price is None]
    if missing_price:
        raise AppException(400, f"Set a price for: {', '.join(missing_price)}")

    # Claim the order first (status guard in the filter) so two concurrent
    # "send invoice" taps can't both deduct stock.
    claimed = await Order.find_one(
        Order.id == order.id, In(Order.status, list(BILLABLE_STATUSES))
    ).update(Set({Order.status: OrderStatus.BILLED}))
    if not getattr(claimed, "modified_count", 0):
        raise AppException(409, "Order was already billed")

    total = 0.0
    for item in available:
        if item.product_id:
            await deduct_stock(item.product_id, item.quantity, shop_id=order.shop_id)
        total += float(item.unit_price) * item.quantity

    total = round(total, 2)
    order.total_amount = total
    order.status = OrderStatus.BILLED
    await order.save()
    return total
