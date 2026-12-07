from app.utils.time import utcnow
import uuid
import enum
from datetime import datetime
from pydantic import Field
from beanie import Document


class ProductStatus(str, enum.Enum):
    ACTIVE = "active"
    OUT_OF_STOCK = "out_of_stock"


class Product(Document):
    """Module 2: AI-Powered Cataloging. Populated either proactively
    (photo -> AI extraction -> seller confirms price/stock) or
    Just-in-Time while fulfilling an order. `status` flips to
    OUT_OF_STOCK at zero stock but the document is never deleted."""

    id: uuid.UUID = Field(default_factory=uuid.uuid4)
    shop_id: uuid.UUID | None = None
    prospect_id: uuid.UUID | None = None
    brand_name: str | None = None
    product_name: str
    net_weight: str | None = None
    price: float
    stock_quantity: int = 0
    status: ProductStatus = ProductStatus.ACTIVE
    image_url: str | None = None
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)

    class Settings:
        name = "products"
        indexes = ["shop_id", "prospect_id"]
