import uuid
from datetime import datetime
from sqlalchemy import String, DateTime
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column
from app.core.database import Base


class ShopProspect(Base):
    """Stores merchant lead info captured from physical store banners before
    phone verification (Module 1 extension). Preserved for tracking both
    converted and unreached prospects."""

    __tablename__ = "shop_prospects"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    shop_name: Mapped[str | None] = mapped_column(String(255))
    address: Mapped[str | None] = mapped_column(String(1000))
    phone_number: Mapped[str | None] = mapped_column(String(200), index=True)
    gst_number: Mapped[str | None] = mapped_column(String(100))
    banner_image_url: Mapped[str | None] = mapped_column(String(500))
    payment_qr_url: Mapped[str | None] = mapped_column(String(500))
    notes: Mapped[str | None] = mapped_column(String(500))
    status: Mapped[str] = mapped_column(String(20), default="DRAFT", index=True)  # DRAFT, PITCHED, CONVERTED
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
