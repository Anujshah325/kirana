from decimal import Decimal, ROUND_HALF_UP
from beanie.operators import In, Set
from app.core.exceptions import AppException
from app.models.order import Order, OrderItemStatus, OrderStatus
from app.services.inventory_service import deduct_stock

BILLABLE_STATUSES = (OrderStatus.PENDING, OrderStatus.FULFILLING)


def _check_billable(order: Order) -> list:
    available = [i for i in order.items if i.status == OrderItemStatus.AVAILABLE]
    if not available:
        raise AppException(400, "Mark at least one item as available before sending the bill")
    missing_price = [i.requested_name for i in available if i.unit_price is None]
    if missing_price:
        raise AppException(400, f"Set a price for: {', '.join(missing_price)}")
    return available


def bill_total(items) -> float:
    """Sum in Decimal so e.g. 3 x 19.99 is exactly 59.97, not 59.969999..."""
    total = sum((Decimal(str(i.unit_price)) * i.quantity for i in items), Decimal("0"))
    return float(total.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


async def finalize_bill_and_deduct_stock(db, order: Order) -> float:
    """Computes the total from AVAILABLE items only, then deducts stock
    from corresponding products. Only runs once per order: billing an
    already billed/paid/cancelled order would deduct stock twice."""
    if order.status not in BILLABLE_STATUSES:
        raise AppException(400, f"Order is already {order.status.value} and can't be billed again")
    _check_billable(order)  # fail fast with a clear message

    # Claim the order first (status guard in the filter) so two concurrent
    # "send invoice" taps can't both deduct stock, and items can no longer
    # change (item updates only match editable orders).
    claimed = await Order.find_one(
        Order.id == order.id, In(Order.status, list(BILLABLE_STATUSES))
    ).update(Set({Order.status: OrderStatus.BILLED}))
    if not getattr(claimed, "modified_count", 0):
        raise AppException(409, "Order was already billed or cancelled")

    # Bill from the order as it is NOW: an item marked a split second
    # before this request must be on the bill.
    fresh = await Order.find_one(Order.id == order.id)
    try:
        available = _check_billable(fresh)
    except AppException:
        # Changed under us into something unbillable: give it back.
        await Order.find_one(Order.id == order.id, Order.status == OrderStatus.BILLED).update(
            Set({Order.status: OrderStatus.FULFILLING})
        )
        raise

    for item in available:
        if item.product_id:
            await deduct_stock(item.product_id, item.quantity, shop_id=fresh.shop_id)

    total = bill_total(available)
    await Order.find_one(Order.id == order.id).update(Set({Order.total_amount: total}))
    order.total_amount, order.status, order.items = total, OrderStatus.BILLED, fresh.items
    return total
