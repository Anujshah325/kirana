import uuid
from pydantic import BaseModel, ConfigDict, Field, field_validator
from app.utils.validators import check_name, check_optional_url

_URL_FIELDS = ("banner_image_url", "payment_qr_url")


class ShopCreate(BaseModel):
    shop_name: str = Field(min_length=1, max_length=200)
    address: str | None = Field(default=None, max_length=500)
    category: str | None = Field(default=None, max_length=100)
    gst_number: str | None = Field(default=None, max_length=20)
    banner_image_url: str | None = None
    payment_qr_url: str | None = None
    prospect_id: uuid.UUID | None = None

    _name = field_validator("shop_name")(check_name)
    _urls = field_validator(*_URL_FIELDS)(check_optional_url)


class ShopUpdate(BaseModel):
    # shop_name may be left out, but not set to null/blank: every shop
    # needs a name (a null one would break reading the shop back).
    shop_name: str | None = Field(default=None, min_length=1, max_length=200)
    address: str | None = Field(default=None, max_length=500)
    category: str | None = Field(default=None, max_length=100)
    gst_number: str | None = Field(default=None, max_length=20)
    banner_image_url: str | None = None
    payment_qr_url: str | None = None

    _name = field_validator("shop_name")(check_name)
    _urls = field_validator(*_URL_FIELDS)(check_optional_url)


class ShopRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    shop_name: str
    address: str | None
    category: str | None
    gst_number: str | None = None
    banner_image_url: str | None = None
    payment_qr_url: str | None = None
    qr_token: str
    is_active: bool = True


class ShopQRResponse(BaseModel):
    qr_token: str
    qr_image_base64: str
