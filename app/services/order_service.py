import uuid
from app.models.order import Order, OrderItem, OrderItemStatus, OrderStatus
from app.models.user import User


async def create_order(db, buyer_id: uuid.UUID, shop_id: uuid.UUID,
                        items: list[dict], source) -> Order:
    buyer = await User.find_one(User.id == buyer_id)
    order_id = uuid.uuid4()
    order_items = [
        OrderItem(
            id=uuid.uuid4(),
            order_id=order_id,
            requested_name=item["requested_name"],
            quantity=item.get("quantity", 1),
            product_id=item.get("product_id"),
        )
        for item in items
    ]
    order = Order(
        id=order_id,
        buyer_id=buyer_id,
        shop_id=shop_id,
        source=source,
        status=OrderStatus.PENDING,
        buyer_name=buyer.name if buyer else None,
        buyer_phone=buyer.phone_number if buyer else None,
        items=order_items,
    )
    await order.insert()
    return order


async def mark_item_status(db, order_item: OrderItem, status: OrderItemStatus,
                            unit_price: float | None, product_id: uuid.UUID | None) -> OrderItem:
    """The Bucket System: called once per item as the seller physically
    picks it off the shelf and marks Available / Not Available."""
    order_item.status = status
    if unit_price is not None:
        order_item.unit_price = unit_price
    if product_id is not None:
        order_item.product_id = product_id

    order = await Order.find_one(Order.id == order_item.order_id)
    if order:
        for idx, item in enumerate(order.items):
            if item.id == order_item.id:
                order.items[idx] = order_item
                break
        await order.save()

    return order_item
