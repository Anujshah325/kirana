from app.utils.time import utcnow
import uuid
from datetime import datetime
from pydantic import Field
from beanie import Document


class Shop(Document):
    """Module 1: a Seller's storefront. `qr_token` is the signed payload
    printed on the physical counter QR code (see services/qr_service.py)."""

    id: uuid.UUID = Field(default_factory=uuid.uuid4)
    owner_id: uuid.UUID
    shop_name: str
    address: str | None = None
    category: str | None = None
    gst_number: str | None = None
    banner_image_url: str | None = None
    payment_qr_url: str | None = None
    qr_token: str
    # Set False by an admin to pause the shop: customers can still see it
    # but can't place new orders. Existing orders can still be completed.
    is_active: bool = True
    created_at: datetime = Field(default_factory=utcnow)

    class Settings:
        name = "shops"
        indexes = ["owner_id", "qr_token"]
