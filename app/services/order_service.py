import uuid
from beanie.operators import In
from app.core.exceptions import AppException
from app.models.catalog import Product
from app.models.order import Order, OrderItem, OrderItemStatus, OrderStatus
from app.models.shop import Shop
from app.models.user import User

MAX_ITEM_QUANTITY = 10_000


def _clean_items(items: list[dict]) -> list[dict]:
    """Drops malformed rows (e.g. from AI voice parsing) and clamps
    quantities to a sane positive integer."""
    cleaned = []
    for item in items or []:
        if not isinstance(item, dict):
            continue
        name = str(item.get("requested_name") or "").strip()
        if not name:
            continue
        try:
            qty = int(float(item.get("quantity") or 1))
        except (TypeError, ValueError):
            qty = 1
        cleaned.append({
            "requested_name": name[:200],
            "quantity": min(max(qty, 1), MAX_ITEM_QUANTITY),
            "product_id": item.get("product_id"),
        })
    return cleaned


async def create_order(db, buyer_id: uuid.UUID, shop_id: uuid.UUID,
                        items: list[dict], source, transcript: str | None = None,
                        ai_call_id: uuid.UUID | None = None) -> Order:
    shop = await Shop.find_one(Shop.id == shop_id)
    if not shop:
        raise AppException(404, "Shop not found")

    items = _clean_items(items)
    if not items:
        raise AppException(400, "Order has no items")

    # A buyer-supplied product_id must belong to this shop — otherwise
    # billing would deduct stock from another seller's catalog.
    requested_ids = []
    for item in items:
        pid = item["product_id"]
        if pid is not None and not isinstance(pid, uuid.UUID):
            try:
                pid = uuid.UUID(str(pid))
            except ValueError:
                pid = None
        item["product_id"] = pid
        if pid:
            requested_ids.append(pid)
    valid_ids = set()
    if requested_ids:
        rows = await Product.find(In(Product.id, requested_ids), Product.shop_id == shop_id).to_list()
        valid_ids = {p.id for p in rows}

    buyer = await User.find_one(User.id == buyer_id)
    order_id = uuid.uuid4()
    order_items = [
        OrderItem(
            id=uuid.uuid4(),
            order_id=order_id,
            requested_name=item["requested_name"],
            quantity=item["quantity"],
            product_id=item["product_id"] if item["product_id"] in valid_ids else None,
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
        transcript=transcript[:1000] if transcript else None,
        ai_call_id=ai_call_id,
    )
    await order.insert()
    return order


async def mark_item_status(db, order: Order, item_id: uuid.UUID, status: OrderItemStatus,
                            unit_price: float | None, product_id: uuid.UUID | None) -> OrderItem:
    """The Bucket System: called once per item as the seller physically
    picks it off the shelf and marks Available / Not Available."""
    if order.status not in (OrderStatus.PENDING, OrderStatus.FULFILLING):
        raise AppException(400, f"Order is already {order.status.value}; items can't be changed")

    order_item = next((i for i in order.items if i.id == item_id), None)
    if not order_item:
        raise AppException(404, "Order item not found")

    if product_id is not None:
        product = await Product.find_one(Product.id == product_id, Product.shop_id == order.shop_id)
        if not product:
            raise AppException(404, "Product not found in this shop")
        order_item.product_id = product_id
        if unit_price is None and order_item.unit_price is None:
            unit_price = product.price
    if unit_price is not None:
        order_item.unit_price = unit_price
    order_item.status = status

    order.status = OrderStatus.FULFILLING
    await order.save()
    return order_item
