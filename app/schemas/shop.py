import uuid
from pydantic import BaseModel, ConfigDict


class ShopCreate(BaseModel):
    shop_name: str
    address: str | None = None
    category: str | None = None
    gst_number: str | None = None
    banner_image_url: str | None = None
    payment_qr_url: str | None = None
    prospect_id: uuid.UUID | None = None


class ShopUpdate(BaseModel):
    shop_name: str | None = None
    address: str | None = None
    category: str | None = None
    gst_number: str | None = None
    banner_image_url: str | None = None
    payment_qr_url: str | None = None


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


class ShopQRResponse(BaseModel):
    qr_token: str
    qr_image_base64: str
