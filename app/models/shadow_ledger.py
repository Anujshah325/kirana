from app.utils.time import utcnow
import uuid
import enum
from datetime import datetime
from pydantic import Field
from beanie import Document


class ShadowStatus(str, enum.Enum):
    PENDING_UNCLAIMED = "pending_unclaimed"
    INVITED = "invited"
    CLAIMED = "claimed"


class PendingTransaction(Document):
    """Module 7: a transaction an app user logged against a phone number
    that isn't registered yet."""

    id: uuid.UUID = Field(default_factory=uuid.uuid4)
    initiator_user_id: uuid.UUID
    counterparty_phone: str
    counterparty_name: str | None = None
    amount: float
    description: str | None = None
    status: ShadowStatus = ShadowStatus.PENDING_UNCLAIMED
    claimed_by_user_id: uuid.UUID | None = None
    claimed_at: datetime | None = None
    created_at: datetime = Field(default_factory=utcnow)

    class Settings:
        name = "pending_transactions"
        indexes = ["counterparty_phone", "initiator_user_id"]
