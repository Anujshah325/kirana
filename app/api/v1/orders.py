import re
import uuid
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Form
from app.ai import context as ai_context
from app.core.rate_limit import ai_limit_per_user
from app.api.deps import get_current_user, get_current_buyer, get_current_seller
from app.models.user import User, UserRole
from app.models.shop import Shop
from app.models.order import Order, OrderStatus, OrderSource
from app.schemas.order import (
    OrderCreate, OrderRead, OrderItemStatusUpdate,
    OrderItemRead, OrderListResponse,
)
from app.services.order_service import cancel_order, create_order, mark_item_status
from app.services.speech_service import transcribe_audio, parse_order_from_transcript
from app.services.storage_service import read_audio_upload
from app.services.authorization import get_owned_shop, get_owned_order
from app.websockets.order_socket import manager

router = APIRouter()


@router.post("", response_model=OrderRead)
async def place_order(payload: OrderCreate, buyer: User = Depends(get_current_buyer)):
    """Covers catalog-tap and free-text ordering."""
    items = [item.model_dump() for item in payload.items]
    order = await create_order(None, buyer.id, payload.shop_id, items, payload.source)
    await manager.push_new_order(payload.shop_id, {"event": "new_order", "order_id": str(order.id)})
    return order


@router.post("/voice", response_model=OrderRead, dependencies=[Depends(ai_limit_per_user)])
async def place_voice_order(
    shop_id: uuid.UUID = Form(...),
    audio: UploadFile = File(...),
    buyer: User = Depends(get_current_buyer),
):
    """Voice Ordering: audio upload -> STT -> structured items -> order.

    Takes the recording as a multipart upload (like the other voice
    endpoints). It used to take an `audio_url` and download it
    server-side, which let any buyer make the server fetch arbitrary
    URLs, including internal network addresses."""
    audio_bytes, filename = await read_audio_upload(audio)
    transcript = await transcribe_audio(audio_bytes, filename=filename)
    parsed_items = await parse_order_from_transcript(transcript)
    if not parsed_items:
        raise HTTPException(
            status_code=422,
            detail="We couldn't make out any items in that recording. Please try again, or type your order.",
        )
    order = await create_order(None, buyer.id, shop_id, parsed_items, OrderSource.VOICE,
                               transcript=transcript, ai_call_id=ai_context.last_call_id())
    await manager.push_new_order(shop_id, {"event": "new_order", "order_id": str(order.id)})
    return order


@router.get("/mine", response_model=OrderListResponse)
async def list_my_orders(status: OrderStatus | None = None, limit: int = 20, offset: int = 0,
                         buyer: User = Depends(get_current_buyer)):
    """Buyer's own order history, newest first. (Declared before
    /{order_id} so "mine" isn't parsed as an order id.)"""
    limit = min(max(limit, 1), 100)
    offset = max(offset, 0)
    criteria = {"buyer_id": buyer.id}
    if status:
        criteria["status"] = status
    rows = await Order.find(criteria).sort("-created_at").skip(offset).limit(limit + 1).to_list()
    return OrderListResponse(items=rows[:limit], has_more=len(rows) > limit)


@router.get("/shops/{shop_id}", response_model=OrderListResponse)
async def list_shop_orders(shop_id: uuid.UUID, status: OrderStatus | None = None, q: str | None = None,
                            limit: int = 20, offset: int = 0,
                            seller: User = Depends(get_current_seller)):
    """Seller's incoming-orders feed."""
    await get_owned_shop(None, shop_id, seller.id)
    limit = min(max(limit, 1), 100)
    offset = max(offset, 0)

    criteria = {"shop_id": shop_id}
    if status:
        criteria["status"] = status
    if q:
        pattern = re.escape(q[:100])  # user text is a literal search, not a regex
        criteria["$or"] = [
            {"buyer_name": {"$regex": pattern, "$options": "i"}},
            {"buyer_phone": {"$regex": pattern, "$options": "i"}},
        ]

    rows = await Order.find(criteria).sort("-created_at").skip(offset).limit(limit + 1).to_list()
    return OrderListResponse(items=rows[:limit], has_more=len(rows) > limit)


@router.get("/{order_id}", response_model=OrderRead)
async def get_order(order_id: uuid.UUID, user: User = Depends(get_current_user)):
    """Viewable by the buyer who placed it, or the seller who owns the shop."""
    order = await Order.find_one(Order.id == order_id)
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")

    if order.buyer_id == user.id:
        return order

    shop = await Shop.find_one(Shop.id == order.shop_id)
    if shop and shop.owner_id == user.id:
        return order

    raise HTTPException(status_code=404, detail="Order not found")


@router.patch("/{order_id}/items/{item_id}", response_model=OrderItemRead)
async def update_order_item(order_id: uuid.UUID, item_id: uuid.UUID, payload: OrderItemStatusUpdate,
                             seller: User = Depends(get_current_seller)):
    """The Bucket System: seller marks each requested item Available or Not Available."""
    order = await get_owned_order(None, order_id, seller.id)
    return await mark_item_status(None, order, item_id, payload.status, payload.unit_price, payload.product_id)


@router.post("/{order_id}/cancel", response_model=OrderRead)
async def cancel(order_id: uuid.UUID, user: User = Depends(get_current_user)):
    """Cancels an order that hasn't been billed yet.

    The shop's owner can cancel while it's pending or being packed. The
    buyer who placed it can cancel only while it's still pending (once
    the seller starts picking items, they have to ask the shop)."""
    order = await Order.find_one(Order.id == order_id)
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")

    if order.buyer_id == user.id:
        if order.status != OrderStatus.PENDING:
            raise HTTPException(
                status_code=400,
                detail="The shop has already started on this order. Ask them to cancel it.",
            )
        # Guard on PENDING atomically, so it can't slip past a seller who
        # starts packing at the same moment.
        result = await Order.find_one(
            Order.id == order_id, Order.status == OrderStatus.PENDING
        ).update({"$set": {"status": OrderStatus.CANCELLED}})
        if not getattr(result, "modified_count", 0):
            raise HTTPException(
                status_code=400,
                detail="The shop has already started on this order. Ask them to cancel it.",
            )
        cancelled = await Order.find_one(Order.id == order_id)
        await manager.push_new_order(order.shop_id, {"event": "order_cancelled", "order_id": str(order_id)})
        return cancelled

    if user.role != UserRole.SELLER:
        raise HTTPException(status_code=404, detail="Order not found")
    order = await get_owned_order(None, order_id, user.id)
    return await cancel_order(order)
