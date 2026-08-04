import uuid
import enum
from datetime import datetime
from sqlalchemy import String, Numeric, ForeignKey, DateTime, Enum as SAEnum
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column
from app.core.database import Base


class LedgerType(str, enum.Enum):
    INCOME = "income"    # feeds the Seller's Sales Track
    EXPENSE = "expense"  # feeds the Buyer's Expense Track


class LedgerSource(str, enum.Enum):
    ORDER = "order"                   # auto-generated from a completed in-app order
    VOICE_LOG = "voice_log"           # Fallback A
    BILL_OCR = "bill_ocr"             # Fallback B
    SHADOW_LEDGER = "shadow_ledger"   # Fallback C, reconciled on claim
    MANUAL = "manual"


class LedgerEntry(Base):
    """Module 6: the single table backing both the Seller's Sales Track
    and the Buyer's Expense Track, disambiguated by `type` + `user_id`."""

    __tablename__ = "ledger_entries"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False, index=True)
    order_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("orders.id"))
    type: Mapped[LedgerType] = mapped_column(SAEnum(LedgerType), nullable=False)
    source: Mapped[LedgerSource] = mapped_column(SAEnum(LedgerSource), nullable=False)
    amount: Mapped[float] = mapped_column(Numeric(10, 2), nullable=False)
    category: Mapped[str | None] = mapped_column(String(80))
    description: Mapped[str | None] = mapped_column(String(300))
    counterparty_name: Mapped[str | None] = mapped_column(String(120))
    counterparty_phone: Mapped[str | None] = mapped_column(String(15))
    transaction_date: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
