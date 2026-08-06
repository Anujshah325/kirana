import uuid
from fastapi import HTTPException
from app.models.shop import Shop
from app.models.order import Order


async def get_owned_shop(db, shop_id: uuid.UUID, seller_id: uuid.UUID) -> Shop:
    """Fetches a shop and verifies it's owned by this seller. Every
    shop-scoped endpoint (catalog, orders) must call this before acting
    on a shop_id taken from the URL — otherwise any authenticated
    seller could read or modify another seller's shop just by knowing
    its ID. Raises 404 (not 403) for both "doesn't exist" and "not
    yours" so a seller can't even confirm another shop's ID is valid.
    """
    shop = await Shop.find_one(Shop.id == shop_id)
    if not shop or shop.owner_id != seller_id:
        raise HTTPException(status_code=404, detail="Shop not found")
    return shop


async def get_owned_order(db, order_id: uuid.UUID, seller_id: uuid.UUID) -> Order:
    """Fetches an order and verifies it belongs to a shop owned by this
    seller. Used by every endpoint where a seller mutates an order
    (fulfillment, billing, cash payment, cancellation)."""
    order = await Order.find_one(Order.id == order_id)
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")
    shop = await Shop.find_one(Shop.id == order.shop_id)
    if not shop or shop.owner_id != seller_id:
        raise HTTPException(status_code=404, detail="Order not found")
    return order
