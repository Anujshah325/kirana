import uuid
from fastapi import WebSocket


class ConnectionManager:
    """Keeps one live WebSocket connection per shop so a new order can
    be pushed to the seller's phone the instant it's placed, instead of
    relying on polling."""

    def __init__(self):
        self.active_connections: dict[uuid.UUID, list[WebSocket]] = {}

    async def connect(self, shop_id: uuid.UUID, websocket: WebSocket):
        await websocket.accept()
        self.active_connections.setdefault(shop_id, []).append(websocket)

    def disconnect(self, shop_id: uuid.UUID, websocket: WebSocket):
        if shop_id in self.active_connections:
            self.active_connections[shop_id].remove(websocket)

    async def push_new_order(self, shop_id: uuid.UUID, payload: dict):
        for connection in self.active_connections.get(shop_id, []):
            await connection.send_json(payload)


manager = ConnectionManager()
