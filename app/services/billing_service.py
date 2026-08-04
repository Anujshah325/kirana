from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.models.order import Order, OrderItem, OrderItemStatus, OrderStatus
from app.models.catalog import Product, ProductStatus


async def finalize_bill_and_deduct_stock(db: AsyncSession, order: Order) -> float:
    """Computes the total from AVAILABLE items only, then deducts stock
    inside a savepoint so this is atomic — this matters specifically to
    avoid a race condition if two buyers order the last unit of the
    same product at the same time."""
    result = await db.execute(
        select(OrderItem).where(
            OrderItem.order_id == order.id,
            OrderItem.status == OrderItemStatus.AVAILABLE,
        )
    )
    items = result.scalars().all()

    total = 0.0
    async with db.begin_nested():
        for item in items:
            if item.product_id:
                product = await db.get(Product, item.product_id, with_for_update=True)
                if product:
                    product.stock_quantity = max(0, product.stock_quantity - item.quantity)
                    product.status = (
                        ProductStatus.OUT_OF_STOCK if product.stock_quantity == 0 else ProductStatus.ACTIVE
                    )
            total += float(item.unit_price or 0) * item.quantity

    order.total_amount = total
    order.status = OrderStatus.BILLED
    await db.commit()
    return total
