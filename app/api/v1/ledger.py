from beanie.odm.utils.encoder import Encoder
from fastapi import APIRouter, Depends
from app.api.deps import get_current_user
from app.models.user import User
from app.models.ledger import LedgerEntry, LedgerType, LedgerSource
from app.schemas.ledger import LedgerEntryRead, LedgerListResponse, ManualLedgerEntryCreate

router = APIRouter()


async def _paginated_ledger(user_id, entry_type: LedgerType, limit: int, offset: int) -> LedgerListResponse:
    limit = min(max(limit, 1), 100)
    offset = max(offset, 0)  # a negative skip is a database error (500)

    # Total over ALL matching rows, not just this page. Summed in the
    # database rather than by loading every entry into memory.
    # (Directly on the collection: Beanie 2's .aggregate() helper expects
    # PyMongo's async client and fails on the Motor client used here.)
    # Encoded as Beanie stores it (UUIDs as BSON binary): the raw driver
    # can't encode a uuid.UUID itself.
    match = Encoder().encode(
        LedgerEntry.find(LedgerEntry.user_id == user_id, LedgerEntry.type == entry_type).get_filter_query()
    )
    cursor = LedgerEntry.get_pymongo_collection().aggregate([
        {"$match": match},
        {"$group": {"_id": None, "total": {"$sum": "$amount"}}},
    ])
    totals = await cursor.to_list(None)
    total_amount = round(float(totals[0]["total"]), 2) if totals else 0.0

    rows = await LedgerEntry.find(
        LedgerEntry.user_id == user_id, LedgerEntry.type == entry_type
    ).sort("-transaction_date").skip(offset).limit(limit + 1).to_list()

    return LedgerListResponse(items=rows[:limit], has_more=len(rows) > limit, total_amount=total_amount)


@router.get("/sales", response_model=LedgerListResponse)
async def get_sales_track(limit: int = 20, offset: int = 0,
                           seller: User = Depends(get_current_user)):
    """Seller's automatically updated revenue/analytics feed."""
    return await _paginated_ledger(seller.id, LedgerType.INCOME, limit, offset)


@router.get("/expenses", response_model=LedgerListResponse)
async def get_expense_track(limit: int = 20, offset: int = 0,
                             buyer: User = Depends(get_current_user)):
    """Buyer's automatically logged itemized purchases."""
    return await _paginated_ledger(buyer.id, LedgerType.EXPENSE, limit, offset)


@router.post("/manual", response_model=LedgerEntryRead)
async def add_manual_entry(payload: ManualLedgerEntryCreate, user: User = Depends(get_current_user)):
    entry = LedgerEntry(user_id=user.id, source=LedgerSource.MANUAL, **payload.model_dump())
    await entry.insert()
    return entry
