from fastapi import APIRouter, Depends
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession
from app.api.deps import get_db, get_current_user
from app.models.user import User
from app.models.ledger import LedgerEntry, LedgerType, LedgerSource
from app.schemas.ledger import LedgerEntryRead, LedgerListResponse, ManualLedgerEntryCreate

router = APIRouter()


async def _paginated_ledger(db: AsyncSession, user_id, entry_type: LedgerType, limit: int, offset: int) -> LedgerListResponse:
    limit = min(max(limit, 1), 100)
    base_filter = (LedgerEntry.user_id == user_id, LedgerEntry.type == entry_type)

    # Total is computed separately over ALL matching rows, not just the
    # current page — otherwise "Total Revenue" would silently shrink to
    # whatever fits on one page once pagination is in play.
    total_result = await db.execute(select(func.coalesce(func.sum(LedgerEntry.amount), 0)).where(*base_filter))
    total_amount = float(total_result.scalar())

    query = (
        select(LedgerEntry).where(*base_filter)
        .order_by(LedgerEntry.transaction_date.desc())
        .offset(offset).limit(limit + 1)
    )
    result = await db.execute(query)
    rows = result.scalars().all()
    return LedgerListResponse(items=rows[:limit], has_more=len(rows) > limit, total_amount=total_amount)


@router.get("/sales", response_model=LedgerListResponse)
async def get_sales_track(limit: int = 20, offset: int = 0,
                           seller: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """Seller's automatically updated revenue/analytics feed."""
    return await _paginated_ledger(db, seller.id, LedgerType.INCOME, limit, offset)


@router.get("/expenses", response_model=LedgerListResponse)
async def get_expense_track(limit: int = 20, offset: int = 0,
                             buyer: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """Buyer's automatically logged itemized purchases."""
    return await _paginated_ledger(db, buyer.id, LedgerType.EXPENSE, limit, offset)


@router.post("/manual", response_model=LedgerEntryRead)
async def add_manual_entry(payload: ManualLedgerEntryCreate, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    entry = LedgerEntry(user_id=user.id, source=LedgerSource.MANUAL, **payload.model_dump())
    db.add(entry)
    await db.commit()
    await db.refresh(entry)
    return entry
