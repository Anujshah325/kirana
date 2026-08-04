import uuid
import enum
from datetime import datetime
from sqlalchemy import String, Integer, Numeric, ForeignKey, DateTime, Enum as SAEnum
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.core.database import Base


class OrderStatus(str, enum.Enum):
    PENDING = "pending"          # placed by buyer, awaiting seller action
    FULFILLING = "fulfilling"    # seller working through the Bucket System
    BILLED = "billed"            # invoice sent, stock deducted
    PAID = "paid"
    CANCELLED = "cancelled"


class OrderItemStatus(str, enum.Enum):
    REQUESTED = "requested"
    AVAILABLE = "available"
    NOT_AVAILABLE = "not_available"


class OrderSource(str, enum.Enum):
    CATALOG = "catalog"
    TEXT = "text"
    VOICE = "voice"


class Order(Base):
    """Modules 4 & 5: a buyer's in-store order and its fulfillment state."""

    __tablename__ = "orders"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    buyer_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    shop_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("shops.id"), nullable=False, index=True)
    status: Mapped[OrderStatus] = mapped_column(SAEnum(OrderStatus), default=OrderStatus.PENDING)
    source: Mapped[OrderSource] = mapped_column(SAEnum(OrderSource), default=OrderSource.CATALOG)
    total_amount: Mapped[float | None] = mapped_column(Numeric(10, 2))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    items = relationship("OrderItem", back_populates="order", cascade="all, delete-orphan")
    buyer = relationship("User")

    @property
    def buyer_name(self) -> str | None:
        return self.buyer.name if self.buyer else None

    @property
    def buyer_phone(self) -> str | None:
        return self.buyer.phone_number if self.buyer else None


class OrderItem(Base):
    """One line of an order. `product_id` is nullable because a buyer
    can request an item that doesn't exist in the catalog yet — it gets
    resolved when the seller uses Just-in-Time Cataloging (Module 2)."""

    __tablename__ = "order_items"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    order_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("orders.id"), nullable=False)
    product_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("products.id"))
    requested_name: Mapped[str] = mapped_column(String(200), nullable=False)  # raw text/voice request
    quantity: Mapped[int] = mapped_column(Integer, default=1)
    unit_price: Mapped[float | None] = mapped_column(Numeric(10, 2))
    status: Mapped[OrderItemStatus] = mapped_column(SAEnum(OrderItemStatus), default=OrderItemStatus.REQUESTED)

    order = relationship("Order", back_populates="items")
    product = relationship("Product")
