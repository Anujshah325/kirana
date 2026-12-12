import uuid
from datetime import datetime
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, field_validator
from app.utils.validators import check_optional_url


class ProspectUpdate(BaseModel):
    shop_name: str | None = Field(default=None, max_length=200)
    address: str | None = Field(default=None, max_length=500)
    phone_number: str | None = Field(default=None, max_length=20)
    gst_number: str | None = Field(default=None, max_length=20)
    payment_qr_url: str | None = None
    notes: str | None = Field(default=None, max_length=2000)
    # CONVERTED is set only by POST /shops when the prospect is claimed.
    status: Literal["DRAFT", "PITCHED"] | None = None

    _url = field_validator("payment_qr_url")(check_optional_url)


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
    # Set on the scan-banner / scan-voice responses (the AICall that read it).
    ai_call_id: uuid.UUID | None = None
