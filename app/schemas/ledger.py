import uuid
from datetime import datetime
from pydantic import BaseModel, ConfigDict
from app.models.ledger import LedgerType, LedgerSource


class LedgerEntryRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    type: LedgerType
    source: LedgerSource
    amount: float
    category: str | None
    description: str | None
    counterparty_name: str | None
    transaction_date: datetime


class ManualLedgerEntryCreate(BaseModel):
    type: LedgerType
    amount: float
    category: str | None = None
    description: str | None = None
    counterparty_name: str | None = None
    counterparty_phone: str | None = None


class LedgerListResponse(BaseModel):
    items: list[LedgerEntryRead]
    has_more: bool
    total_amount: float
