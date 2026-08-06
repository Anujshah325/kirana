from app.models.order import Order, OrderItemStatus, OrderStatus
from app.models.catalog import Product, ProductStatus


async def finalize_bill_and_deduct_stock(db, order: Order) -> float:
    """Computes the total from AVAILABLE items only, then deducts stock
    from corresponding products."""
    total = 0.0
    for item in order.items:
        if item.status == OrderItemStatus.AVAILABLE:
            if item.product_id:
                product = await Product.find_one(Product.id == item.product_id)
                if product:
                    product.stock_quantity = max(0, product.stock_quantity - item.quantity)
                    product.status = (
                        ProductStatus.OUT_OF_STOCK if product.stock_quantity == 0 else ProductStatus.ACTIVE
                    )
                    await product.save()
            total += float(item.unit_price or 0) * item.quantity

    order.total_amount = total
    order.status = OrderStatus.BILLED
    await order.save()
    return total
