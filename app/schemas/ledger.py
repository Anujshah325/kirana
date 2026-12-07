import uuid
from datetime import datetime
from pydantic import BaseModel, ConfigDict, Field, field_validator
from app.models.ledger import LedgerType, LedgerSource
from app.utils.validators import check_optional_phone

MAX_AMOUNT = 10_000_000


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
    amount: float = Field(gt=0, le=MAX_AMOUNT)
    category: str | None = Field(default=None, max_length=100)
    description: str | None = Field(default=None, max_length=500)
    counterparty_name: str | None = Field(default=None, max_length=200)
    counterparty_phone: str | None = None

    _phone = field_validator("counterparty_phone")(check_optional_phone)


class LedgerListResponse(BaseModel):
    items: list[LedgerEntryRead]
    has_more: bool
    total_amount: float
