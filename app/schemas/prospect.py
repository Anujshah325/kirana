import uuid
from datetime import datetime
from pydantic import BaseModel, ConfigDict


class ProspectUpdate(BaseModel):
    shop_name: str | None = None
    address: str | None = None
    phone_number: str | None = None
    gst_number: str | None = None
    payment_qr_url: str | None = None
    notes: str | None = None
    status: str | None = None


class ProspectRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    shop_name: str | None
    address: str | None
    phone_number: str | None
    gst_number: str | None
    banner_image_url: str | None
    payment_qr_url: str | None = None
    notes: str | None = None
    status: str
    created_at: datetime
    updated_at: datetime
