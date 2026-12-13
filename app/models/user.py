from app.utils.time import utcnow
import uuid
import enum
from datetime import datetime
from pydantic import Field
from typing import Annotated
from beanie import Document, Indexed


class UserRole(str, enum.Enum):
    BUYER = "buyer"
    SELLER = "seller"
    # Platform operator (the /admin dashboard). Only numbers listed in
    # settings.ADMIN_PHONES can sign in with this role.
    ADMIN = "admin"


class User(Document):
    """Covers Module 1 (Onboarding & Identity): a single collection for both
    Buyer and Seller accounts, distinguished by `role`. Shop-specific
    details live in the separate Shop model, owned by a SELLER user."""

    id: uuid.UUID = Field(default_factory=uuid.uuid4)
    # One account per phone number. Unique at the database level so two
    # simultaneous first logins can't create two accounts for one number.
    # Index name stays "phone_number_1" (see app.core.database migration).
    phone_number: Annotated[str, Indexed(unique=True)]
    email: str | None = None
    name: str | None = None
    role: UserRole
    default_payment_preference: str | None = None
    device_token: str | None = None
    is_verified: bool = False
    # Set by an admin: a blocked account can't log in or use its token.
    is_blocked: bool = False
    created_at: datetime = Field(default_factory=utcnow)

    class Settings:
        name = "users"
