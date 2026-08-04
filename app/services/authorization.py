import uuid
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import selectinload
from sqlalchemy.ext.asyncio import AsyncSession
from app.models.shop import Shop
from app.models.order import Order


async def get_owned_shop(db: AsyncSession, shop_id: uuid.UUID, seller_id: uuid.UUID) -> Shop:
    """Fetches a shop and verifies it's owned by this seller. Every
    shop-scoped endpoint (catalog, orders) must call this before acting
    on a shop_id taken from the URL — otherwise any authenticated
    seller could read or modify another seller's shop just by knowing
    its ID. Raises 404 (not 403) for both "doesn't exist" and "not
    yours" so a seller can't even confirm another shop's ID is valid.
    """
    shop = await db.get(Shop, shop_id)
    if not shop or shop.owner_id != seller_id:
        raise HTTPException(status_code=404, detail="Shop not found")
    return shop


async def get_owned_order(db: AsyncSession, order_id: uuid.UUID, seller_id: uuid.UUID) -> Order:
    """Fetches an order and verifies it belongs to a shop owned by this
    seller, with items and buyer eager-loaded. Used by every endpoint
    where a seller mutates an order (fulfillment, billing, cash
    payment, cancellation)."""
    result = await db.execute(
        select(Order)
        .join(Shop, Order.shop_id == Shop.id)
        .where(Order.id == order_id, Shop.owner_id == seller_id)
        .options(selectinload(Order.items), selectinload(Order.buyer))
    )
    order = result.scalar_one_or_none()
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")
    return order
