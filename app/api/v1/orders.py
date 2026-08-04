import uuid
import httpx
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select, or_
from sqlalchemy.orm import selectinload
from sqlalchemy.ext.asyncio import AsyncSession
from app.api.deps import get_db, get_current_user, get_current_buyer, get_current_seller
from app.models.user import User
from app.models.shop import Shop
from app.models.order import Order, OrderItem, OrderStatus
from app.schemas.order import (
    OrderCreate, OrderRead, VoiceOrderCreate, OrderItemStatusUpdate,
    OrderItemRead, OrderListResponse,
)
from app.services.order_service import create_order, mark_item_status
from app.services.speech_service import transcribe_audio, parse_order_from_transcript
from app.services.authorization import get_owned_shop, get_owned_order
from app.websockets.order_socket import manager

router = APIRouter()


@router.post("", response_model=OrderRead)
async def place_order(payload: OrderCreate, buyer: User = Depends(get_current_buyer), db: AsyncSession = Depends(get_db)):
    """Covers catalog-tap and free-text ordering."""
    items = [item.model_dump() for item in payload.items]
    order = await create_order(db, buyer.id, payload.shop_id, items, payload.source)
    await manager.push_new_order(payload.shop_id, {"event": "new_order", "order_id": str(order.id)})
    return order


@router.post("/voice", response_model=OrderRead)
async def place_voice_order(payload: VoiceOrderCreate, buyer: User = Depends(get_current_buyer), db: AsyncSession = Depends(get_db)):
    """Voice Ordering: audio -> STT -> structured items -> order."""
    async with httpx.AsyncClient() as client:
        audio_bytes = (await client.get(payload.audio_url)).content
    transcript = await transcribe_audio(audio_bytes)
    parsed_items = await parse_order_from_transcript(transcript)
    order = await create_order(db, buyer.id, payload.shop_id, parsed_items, "voice")
    await manager.push_new_order(payload.shop_id, {"event": "new_order", "order_id": str(order.id)})
    return order


@router.get("/shops/{shop_id}", response_model=OrderListResponse)
async def list_shop_orders(shop_id: uuid.UUID, status: OrderStatus | None = None, q: str | None = None,
                            limit: int = 20, offset: int = 0,
                            seller: User = Depends(get_current_seller), db: AsyncSession = Depends(get_db)):
    """Seller's incoming-orders feed. Optionally filter by status, e.g.
    ?status=pending for the active queue vs. a BILLED/PAID history view.
    `q` searches the buyer's name and phone number."""
    await get_owned_shop(db, shop_id, seller.id)  # 404s if this isn't the seller's own shop
    limit = min(max(limit, 1), 100)

    query = (
        select(Order).where(Order.shop_id == shop_id)
        .join(User, Order.buyer_id == User.id)
        .options(selectinload(Order.items), selectinload(Order.buyer))
        .order_by(Order.created_at.desc())
    )
    if status:
        query = query.where(Order.status == status)
    if q:
        like = f"%{q}%"
        query = query.where(or_(User.name.ilike(like), User.phone_number.ilike(like)))
    query = query.offset(offset).limit(limit + 1)

    result = await db.execute(query)
    rows = result.scalars().all()
    return OrderListResponse(items=rows[:limit], has_more=len(rows) > limit)


@router.get("/{order_id}", response_model=OrderRead)
async def get_order(order_id: uuid.UUID, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """Viewable by the buyer who placed it, or the seller who owns the
    shop it was placed at — nobody else, and never anonymously."""
    result = await db.execute(
        select(Order).where(Order.id == order_id)
        .options(selectinload(Order.items), selectinload(Order.buyer))
    )
    order = result.scalar_one_or_none()
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")

    if order.buyer_id == user.id:
        return order

    shop = await db.get(Shop, order.shop_id)
    if shop and shop.owner_id == user.id:
        return order

    raise HTTPException(status_code=404, detail="Order not found")


@router.patch("/{order_id}/items/{item_id}", response_model=OrderItemRead)
async def update_order_item(order_id: uuid.UUID, item_id: uuid.UUID, payload: OrderItemStatusUpdate,
                             seller: User = Depends(get_current_seller), db: AsyncSession = Depends(get_db)):
    """The Bucket System: seller marks each requested item Available or
    Not Available while physically picking it off the shelf. For
    unlisted items, the seller calls POST /catalog/shops/{shop_id}/on-the-fly
    instead, which resolves this item as a side effect."""
    order = await get_owned_order(db, order_id, seller.id)
    order_item = next((i for i in order.items if i.id == item_id), None)
    if not order_item:
        raise HTTPException(status_code=404, detail="Order item not found")
    return await mark_item_status(db, order_item, payload.status, payload.unit_price, payload.product_id)


@router.post("/{order_id}/cancel", response_model=OrderRead)
async def cancel_order(order_id: uuid.UUID, seller: User = Depends(get_current_seller), db: AsyncSession = Depends(get_db)):
    """Cancels an order that hasn't been billed yet — e.g. the buyer
    walked out, or every item turned out to be unavailable. Once an
    order is billed or paid, cancelling would leave the stock deduction
    and payment record inconsistent, so it's blocked past that point."""
    order = await get_owned_order(db, order_id, seller.id)
    if order.status not in (OrderStatus.PENDING, OrderStatus.FULFILLING):
        raise HTTPException(status_code=400, detail="Only pending or in-progress orders can be cancelled")
    order.status = OrderStatus.CANCELLED
    await db.commit()
    await db.refresh(order)
    return order
