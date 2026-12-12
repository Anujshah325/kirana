import uuid
from pydantic import BaseModel, ConfigDict, Field, field_validator
from app.models.user import UserRole


class UserBase(BaseModel):
    name: str | None = None
    role: UserRole
    default_payment_preference: str | None = None


class UserUpdate(BaseModel):
    name: str | None = Field(default=None, max_length=100)
    default_payment_preference: str | None = Field(default=None, max_length=50)
    # Mobile app sends its FCM token here after login (FCM tokens are ~160 chars).
    device_token: str | None = Field(default=None, max_length=4096)

    @field_validator("name")
    @classmethod
    def _trim_name(cls, value: str | None) -> str | None:
        # Blank clears the name rather than storing "   ".
        return (value or "").strip() or None


class UserRead(UserBase):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    phone_number: str
    is_verified: bool


class UserQRResponse(BaseModel):
    qr_token: str
    qr_image_base64: str


class UserPublicRead(BaseModel):
    """Deliberately minimal — returned when a seller scans someone's
    identity QR. No email, no payment preference, no internal flags."""
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    name: str | None
    phone_number: str
