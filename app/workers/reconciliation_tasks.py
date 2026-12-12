from app.utils.time import utcnow
import asyncio
import uuid
from datetime import datetime
from app.core.database import init_db
from app.models.shadow_ledger import PendingTransaction, ShadowStatus
from app.models.ledger import LedgerEntry, LedgerType, LedgerSource
from app.models.user import User
from beanie.operators import Set


async def _reconcile(phone_number: str, new_user_id: uuid.UUID) -> None:
    await init_db()
    pending = await PendingTransaction.find(
        PendingTransaction.counterparty_phone == phone_number,
        PendingTransaction.status != ShadowStatus.CLAIMED,
    ).to_list()

    for record in pending:
        # Claim first, atomically: if this runs twice at once (or is
        # retried), each record still becomes exactly one expense entry.
        claimed = await PendingTransaction.find_one(
            PendingTransaction.id == record.id, PendingTransaction.status != ShadowStatus.CLAIMED
        ).update(Set({
            PendingTransaction.status: ShadowStatus.CLAIMED,
            PendingTransaction.claimed_by_user_id: new_user_id,
            PendingTransaction.claimed_at: utcnow(),
        }))
        if not getattr(claimed, "modified_count", 0):
            continue
        initiator = await User.find_one(User.id == record.initiator_user_id)
        await LedgerEntry(
            user_id=new_user_id,
            type=LedgerType.EXPENSE,
            source=LedgerSource.SHADOW_LEDGER,
            amount=record.amount,
            description=record.description,
            counterparty_name=initiator.name if initiator else None,
            counterparty_phone=initiator.phone_number if initiator else None,
            transaction_date=record.created_at,
        ).insert()


def claim_pending_transactions_task(phone_number: str, new_user_id: str):
    """Kept as a plain synchronous wrapper for backwards compatibility.
    Prefer calling ``_reconcile`` directly via FastAPI BackgroundTasks.
    Fired right after a phone number completes OTP verification —
    finds every pending_unclaimed record tied to that number and
    retroactively populates the brand-new user's Expense Track."""
    asyncio.run(_reconcile(phone_number, uuid.UUID(new_user_id)))
