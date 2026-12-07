import uuid
from fastapi import WebSocket
from app.core.logging_config import get_logger

logger = get_logger(__name__)


class ConnectionManager:
    """Keeps live WebSocket connections per shop so a new order can be
    pushed to the seller's phone the instant it's placed, instead of
    relying on polling."""

    def __init__(self):
        self.active_connections: dict[uuid.UUID, list[WebSocket]] = {}

    async def connect(self, shop_id: uuid.UUID, websocket: WebSocket):
        await websocket.accept()
        self.active_connections.setdefault(shop_id, []).append(websocket)

    def disconnect(self, shop_id: uuid.UUID, websocket: WebSocket) -> None:
        """Safe to call more than once / for a socket that was never added."""
        connections = self.active_connections.get(shop_id)
        if not connections:
            return
        try:
            connections.remove(websocket)
        except ValueError:
            pass
        if not connections:
            self.active_connections.pop(shop_id, None)

    async def push_new_order(self, shop_id: uuid.UUID, payload: dict) -> None:
        """Best effort: never raises. A dead socket (seller's phone went
        offline) must not make placing the order fail; it's dropped."""
        for connection in list(self.active_connections.get(shop_id, [])):
            try:
                await connection.send_json(payload)
            except Exception as exc:  # noqa: BLE001 -- any send failure means the socket is gone
                logger.info("Dropping dead order socket for shop %s: %s", shop_id, exc)
                self.disconnect(shop_id, connection)


manager = ConnectionManager()
