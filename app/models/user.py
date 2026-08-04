import uuid
import enum
from datetime import datetime
from sqlalchemy import String, Boolean, DateTime, Enum as SAEnum
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column
from app.core.database import Base


class UserRole(str, enum.Enum):
    BUYER = "buyer"
    SELLER = "seller"


class User(Base):
    """Covers Module 1 (Onboarding & Identity): a single table for both
    Buyer and Seller accounts, distinguished by `role`. Shop-specific
    details live in the separate Shop model, owned by a SELLER user."""

    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    phone_number: Mapped[str] = mapped_column(String(15), unique=True, index=True, nullable=False)
    name: Mapped[str | None] = mapped_column(String(120))
    role: Mapped[UserRole] = mapped_column(SAEnum(UserRole), nullable=False)
    default_payment_preference: Mapped[str | None] = mapped_column(String(20))
    device_token: Mapped[str | None] = mapped_column(String(300))  # FCM token for push notifications
    is_verified: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
