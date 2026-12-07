from app.utils.time import utcnow
import asyncio
import uuid
from datetime import datetime
from app.core.database import init_db
from app.models.shadow_ledger import PendingTransaction, ShadowStatus
from app.models.ledger import LedgerEntry, LedgerType, LedgerSource


async def _reconcile(phone_number: str, new_user_id: uuid.UUID) -> None:
    await init_db()
    pending = await PendingTransaction.find(
        PendingTransaction.counterparty_phone == phone_number,
        PendingTransaction.status != ShadowStatus.CLAIMED,
    ).to_list()

    for record in pending:
        entry = LedgerEntry(
            user_id=new_user_id,
            type=LedgerType.EXPENSE,
            source=LedgerSource.SHADOW_LEDGER,
            amount=record.amount,
            description=record.description,
            transaction_date=record.created_at,
        )
        await entry.insert()
        record.status = ShadowStatus.CLAIMED
        record.claimed_by_user_id = new_user_id
        record.claimed_at = utcnow()
        await record.save()


def claim_pending_transactions_task(phone_number: str, new_user_id: str):
    """Kept as a plain synchronous wrapper for backwards compatibility.
    Prefer calling ``_reconcile`` directly via FastAPI BackgroundTasks.
    Fired right after a phone number completes OTP verification —
    finds every pending_unclaimed record tied to that number and
    retroactively populates the brand-new user's Expense Track."""
    asyncio.run(_reconcile(phone_number, uuid.UUID(new_user_id)))
