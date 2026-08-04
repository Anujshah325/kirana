import base64
import io
import uuid
import qrcode
from itsdangerous import URLSafeSerializer
from app.core.config import settings

_serializer = URLSafeSerializer(settings.JWT_SECRET_KEY, salt="qr-token")


def generate_qr_token(entity_id: uuid.UUID, entity_type: str) -> str:
    """Signed so a QR payload can't be forged or edited client-side —
    only the backend can mint a valid token."""
    return _serializer.dumps({"id": str(entity_id), "type": entity_type})


def decode_qr_token(token: str) -> dict | None:
    try:
        return _serializer.loads(token)
    except Exception:
        return None


def generate_qr_image_base64(data: str) -> str:
    img = qrcode.make(data)
    buffer = io.BytesIO()
    img.save(buffer, format="PNG")
    return base64.b64encode(buffer.getvalue()).decode("utf-8")
