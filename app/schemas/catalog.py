import uuid
from pydantic import BaseModel, ConfigDict, Field, field_validator
from app.models.catalog import ProductStatus
from app.utils.validators import check_name, check_optional_url

MAX_STOCK = 1_000_000
MAX_PRICE = 10_000_000


class ExtractedLabel(BaseModel):
    """Output of the vision AI call in Proactive Cataloging, step 1."""
    brand_name: str | None = None
    product_name: str
    net_weight: str | None = None
    confidence: float
    image_url: str | None = None
    ai_call_id: uuid.UUID | None = None


class ProductCreate(BaseModel):
    brand_name: str | None = Field(default=None, max_length=200)
    product_name: str = Field(min_length=1, max_length=200)
    net_weight: str | None = Field(default=None, max_length=100)
    price: float = Field(ge=0, le=MAX_PRICE)
    stock_quantity: int = Field(default=0, ge=0, le=MAX_STOCK)
    image_url: str | None = None

    _name = field_validator("product_name")(check_name)
    _url = field_validator("image_url")(check_optional_url)


class ProductUpdate(BaseModel):
    price: float | None = Field(default=None, ge=0, le=MAX_PRICE)
    stock_quantity: int | None = Field(default=None, ge=0, le=MAX_STOCK)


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
