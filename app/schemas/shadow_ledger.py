import uuid
from datetime import datetime
from pydantic import BaseModel, ConfigDict, Field, field_validator
from app.models.shadow_ledger import ShadowStatus
from app.utils.validators import check_phone

MAX_AMOUNT = 10_000_000


class DeductItem(BaseModel):
    """A catalog item sold in a cash/udhar sale, for stock deduction.
    Extra keys (e.g. product_name/current_stock echoed back from
    /parse-voice) are ignored."""
    product_id: uuid.UUID
    quantity: int = Field(default=1, gt=0, le=10_000)


class PendingTransactionCreate(BaseModel):
    counterparty_phone: str
    counterparty_name: str | None = Field(default=None, max_length=200)
    amount: float = Field(gt=0, le=MAX_AMOUNT)
    description: str | None = Field(default=None, max_length=500)
    deduct_items: list[DeductItem] | None = Field(default=None, max_length=100)

    _phone = field_validator("counterparty_phone")(check_phone)


class PendingTransactionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    counterparty_phone: str
    counterparty_name: str | None
    amount: float
    description: str | None
    status: ShadowStatus
    created_at: datetime


class LogTransactionResponse(BaseModel):
    """`status` is 'recorded' when the phone number already belongs to
    a verified user (the transaction lands directly in their Expense
    Track, no WhatsApp invite needed), or 'pending_invite' when it's a
    genuinely unregistered number.

    `invite_queued` is True only when a WhatsApp invite was actually
    queued (WhatsApp is configured). The invite is sent after the
    response, so even then delivery isn't guaranteed; when False the
    seller should tell the customer about the app themselves."""
    status: str
    pending_transaction: PendingTransactionRead | None = None
    invite_queued: bool = False
