import uuid
from sqlalchemy import select
from sqlalchemy.orm import selectinload
from sqlalchemy.ext.asyncio import AsyncSession
from app.models.order import Order, OrderItem, OrderItemStatus, OrderStatus


async def create_order(db: AsyncSession, buyer_id: uuid.UUID, shop_id: uuid.UUID,
                        items: list[dict], source) -> Order:
    order = Order(buyer_id=buyer_id, shop_id=shop_id, source=source, status=OrderStatus.PENDING)
    db.add(order)
    await db.flush()  # assigns order.id before we attach items

    for item in items:
        db.add(OrderItem(
            order_id=order.id,
            requested_name=item["requested_name"],
            quantity=item.get("quantity", 1),
            product_id=item.get("product_id"),
        ))
    await db.commit()

    # Re-fetch with `items` eagerly loaded. A plain `db.refresh(order)`
    # only refreshes scalar columns — accessing the `items` relationship
    # afterwards (e.g. while FastAPI serializes OrderRead) happens
    # outside any awaited DB context and raises MissingGreenlet under
    # the async driver. selectinload sidesteps that entirely.
    result = await db.execute(
        select(Order).where(Order.id == order.id)
        .options(selectinload(Order.items), selectinload(Order.buyer))
    )
    return result.scalar_one()


async def mark_item_status(db: AsyncSession, order_item: OrderItem, status: OrderItemStatus,
                            unit_price: float | None, product_id: uuid.UUID | None) -> OrderItem:
    """The Bucket System: called once per item as the seller physically
    picks it off the shelf and marks Available / Not Available."""
    order_item.status = status
    if unit_price is not None:
        order_item.unit_price = unit_price
    if product_id is not None:
        order_item.product_id = product_id
    await db.commit()
    await db.refresh(order_item)
    return order_item
