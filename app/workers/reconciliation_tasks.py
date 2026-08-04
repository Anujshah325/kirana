import asyncio
import uuid
from datetime import datetime
from sqlalchemy import select
from app.workers.celery_app import celery_app
from app.core.database import AsyncSessionLocal
from app.models.shadow_ledger import PendingTransaction, ShadowStatus
from app.models.ledger import LedgerEntry, LedgerType, LedgerSource


async def _reconcile(phone_number: str, new_user_id: uuid.UUID) -> None:
    async with AsyncSessionLocal() as db:
        result = await db.execute(
            select(PendingTransaction).where(
                PendingTransaction.counterparty_phone == phone_number,
                PendingTransaction.status != ShadowStatus.CLAIMED,
            )
        )
        pending = result.scalars().all()

        for record in pending:
            db.add(LedgerEntry(
                user_id=new_user_id,
                type=LedgerType.EXPENSE,
                source=LedgerSource.SHADOW_LEDGER,
                amount=record.amount,
                description=record.description,
                transaction_date=record.created_at,
            ))
            record.status = ShadowStatus.CLAIMED
            record.claimed_by_user_id = new_user_id
            record.claimed_at = datetime.utcnow()

        await db.commit()


@celery_app.task(name="reconciliation.claim_pending_transactions")
def claim_pending_transactions_task(phone_number: str, new_user_id: str):
    """Fired right after a phone number completes OTP verification —
    finds every pending_unclaimed record tied to that number and
    retroactively populates the brand-new user's Expense Track."""
    asyncio.run(_reconcile(phone_number, uuid.UUID(new_user_id)))
