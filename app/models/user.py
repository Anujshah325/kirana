import uuid
import enum
from datetime import datetime
from pydantic import Field
from beanie import Document


class UserRole(str, enum.Enum):
    BUYER = "buyer"
    SELLER = "seller"


class User(Document):
    """Covers Module 1 (Onboarding & Identity): a single collection for both
    Buyer and Seller accounts, distinguished by `role`. Shop-specific
    details live in the separate Shop model, owned by a SELLER user."""

    id: uuid.UUID = Field(default_factory=uuid.uuid4)
    phone_number: str
    email: str | None = None
    name: str | None = None
    role: UserRole
    default_payment_preference: str | None = None
    device_token: str | None = None
    is_verified: bool = False
    created_at: datetime = Field(default_factory=datetime.utcnow)

    class Settings:
        name = "users"
        indexes = ["phone_number"]
