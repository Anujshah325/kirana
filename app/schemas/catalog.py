import uuid
from pydantic import BaseModel, ConfigDict
from app.models.catalog import ProductStatus


class ExtractedLabel(BaseModel):
    """Output of the vision AI call in Proactive Cataloging, step 1."""
    brand_name: str | None = None
    product_name: str
    net_weight: str | None = None
    confidence: float
    image_url: str | None = None


class ProductCreate(BaseModel):
    brand_name: str | None = None
    product_name: str
    net_weight: str | None = None
    price: float
    stock_quantity: int = 0
    image_url: str | None = None


class ProductUpdate(BaseModel):
    price: float | None = None
    stock_quantity: int | None = None


class ProductRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    shop_id: uuid.UUID | None = None
    prospect_id: uuid.UUID | None = None
    brand_name: str | None
    product_name: str
    net_weight: str | None
    price: float
    stock_quantity: int
    status: ProductStatus
    image_url: str | None


class OnTheFlyProductCreate(ProductCreate):
    """Just-in-Time Cataloging: also resolves the buyer's unlisted
    order item in the same call."""
    order_item_id: uuid.UUID


class ProductListResponse(BaseModel):
    items: list[ProductRead]
    has_more: bool
