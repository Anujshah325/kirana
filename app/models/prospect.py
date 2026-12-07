from app.utils.time import utcnow
import uuid
from datetime import datetime
from pydantic import Field
from beanie import Document


class ShopProspect(Document):
    """Stores merchant lead info captured from physical store banners before
    phone verification (Module 1 extension). Preserved for tracking both
    converted and unreached prospects."""

    id: uuid.UUID = Field(default_factory=uuid.uuid4)
    shop_name: str | None = None
    address: str | None = None
    phone_number: str | None = None
    gst_number: str | None = None
    banner_image_url: str | None = None
    payment_qr_url: str | None = None
    notes: str | None = None
    status: str = "DRAFT"  # DRAFT, PITCHED, CONVERTED
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)

    class Settings:
        name = "shop_prospects"
        indexes = ["phone_number", "status"]
