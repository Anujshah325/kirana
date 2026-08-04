import uuid
import enum
from datetime import datetime
from sqlalchemy import String, Numeric, ForeignKey, DateTime, Enum as SAEnum
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column
from app.core.database import Base


class ShadowStatus(str, enum.Enum):
    PENDING_UNCLAIMED = "pending_unclaimed"
    INVITED = "invited"   # WhatsApp message queued/sent
    CLAIMED = "claimed"   # non-user signed up and OTP-verified


class PendingTransaction(Base):
    """Module 7: a transaction an app user logged against a phone number
    that isn't registered yet. Reconciled into a real LedgerEntry the
    moment that phone number completes OTP verification
    (see workers/reconciliation_tasks.py)."""

    __tablename__ = "pending_transactions"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    initiator_user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    counterparty_phone: Mapped[str] = mapped_column(String(15), nullable=False, index=True)
    counterparty_name: Mapped[str | None] = mapped_column(String(120))
    amount: Mapped[float] = mapped_column(Numeric(10, 2), nullable=False)
    description: Mapped[str | None] = mapped_column(String(300))
    status: Mapped[ShadowStatus] = mapped_column(SAEnum(ShadowStatus), default=ShadowStatus.PENDING_UNCLAIMED)
    claimed_by_user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    claimed_at: Mapped[datetime | None] = mapped_column(DateTime)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
