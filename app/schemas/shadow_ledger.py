import uuid
from datetime import datetime
from pydantic import BaseModel, ConfigDict
from app.models.shadow_ledger import ShadowStatus


class PendingTransactionCreate(BaseModel):
    counterparty_phone: str
    counterparty_name: str | None = None
    amount: float
    description: str | None = None
    deduct_items: list[dict] | None = None  # Optional list of items [{"product_id": str, "quantity": int}] for catalog stock deduction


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
    genuinely unregistered number."""
    status: str
    pending_transaction: PendingTransactionRead | None = None
