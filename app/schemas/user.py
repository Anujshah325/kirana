import uuid
from pydantic import BaseModel, ConfigDict
from app.models.user import UserRole


class UserBase(BaseModel):
    name: str | None = None
    role: UserRole
    default_payment_preference: str | None = None


class UserUpdate(BaseModel):
    name: str | None = None
    default_payment_preference: str | None = None
    device_token: str | None = None  # mobile app sends its FCM token here after login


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
