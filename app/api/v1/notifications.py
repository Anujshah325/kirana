import uuid
from fastapi import APIRouter, WebSocket, WebSocketDisconnect, Query, Depends
from sqlalchemy.ext.asyncio import AsyncSession
from app.api.deps import get_db
from app.core.security import decode_access_token
from app.models.user import User
from app.models.shop import Shop
from app.websockets.order_socket import manager

router = APIRouter()


@router.websocket("/ws/shops/{shop_id}/orders")
async def order_updates_socket(websocket: WebSocket, shop_id: uuid.UUID,
                                token: str = Query(...), db: AsyncSession = Depends(get_db)):
    """Seller's app holds this connection open to receive new orders in
    real time while working the counter, instead of polling.

    Auth is via a `token` query param (a browser's native WebSocket API
    can't set an Authorization header) — verified against a real user
    AND ownership of this specific shop before the connection is
    accepted, same as every other shop-scoped endpoint."""
    payload = decode_access_token(token)
    if not payload:
        await websocket.close(code=4401)
        return

    user = await db.get(User, uuid.UUID(payload["sub"]))
    shop = await db.get(Shop, shop_id)
    if not user or not shop or shop.owner_id != user.id:
        await websocket.close(code=4403)
        return

    await manager.connect(shop_id, websocket)
    try:
        while True:
            await websocket.receive_text()  # keep-alive ping from client
    except WebSocketDisconnect:
        manager.disconnect(shop_id, websocket)
