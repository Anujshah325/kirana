import uuid
from fastapi import APIRouter, WebSocket, WebSocketDisconnect, Query
from app.core.security import decode_access_token
from app.models.user import User
from app.models.shop import Shop
from app.websockets.order_socket import manager

router = APIRouter()


@router.websocket("/ws/shops/{shop_id}/orders")
async def order_updates_socket(websocket: WebSocket, shop_id: uuid.UUID,
                                token: str = Query(...)):
    """Seller's app holds this connection open to receive new orders in
    real time while working the counter, instead of polling."""
    payload = decode_access_token(token)
    try:
        user_id = uuid.UUID(str(payload.get("sub"))) if payload else None
    except (ValueError, TypeError):
        user_id = None
    if user_id is None:
        await websocket.close(code=4401)
        return

    user = await User.find_one(User.id == user_id)
    shop = await Shop.find_one(Shop.id == shop_id)
    if not user or user.is_blocked or not shop or shop.owner_id != user.id:
        await websocket.close(code=4403)
        return

    await manager.connect(shop_id, websocket)
    try:
        while True:
            await websocket.receive_text()  # keep-alive ping from client
    except WebSocketDisconnect:
        pass
    finally:
        manager.disconnect(shop_id, websocket)
