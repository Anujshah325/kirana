import uuid
from datetime import datetime
from sqlalchemy import String, ForeignKey, DateTime
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.core.database import Base


class Shop(Base):
    """Module 1: a Seller's storefront. `qr_token` is the signed payload
    printed on the physical counter QR code (see services/qr_service.py)."""

    __tablename__ = "shops"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    owner_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    shop_name: Mapped[str] = mapped_column(String(255), nullable=False)
    address: Mapped[str | None] = mapped_column(String(1000))
    category: Mapped[str | None] = mapped_column(String(150))
    gst_number: Mapped[str | None] = mapped_column(String(100))
    banner_image_url: Mapped[str | None] = mapped_column(String(500))
    payment_qr_url: Mapped[str | None] = mapped_column(String(500))
    qr_token: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    owner = relationship("User")
