import re
import uuid
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, UploadFile, File, Form
from app.ai import context as ai_context
from app.core.rate_limit import ai_limit_per_user
from app.api.deps import get_current_user
from app.models.user import User
from app.models.shop import Shop
from app.models.catalog import Product, ProductStatus
from app.models.shadow_ledger import PendingTransaction, ShadowStatus
from app.models.ledger import LedgerEntry, LedgerType, LedgerSource
from app.schemas.shadow_ledger import PendingTransactionCreate, LogTransactionResponse
from app.workers.whatsapp_tasks import send_shadow_invite_task
from app.services.whatsapp_service import is_whatsapp_configured
from app.services.speech_service import transcribe_audio, parse_voice_sale_log
from app.services.storage_service import read_audio_upload
from app.services.inventory_service import deduct_stock

router = APIRouter()

MAX_MATCHED_QTY = 10_000  # same cap as an explicit deduct item


def match_products_in_text(text: str | None, products: list[Product]) -> list[dict]:
    """Matches catalog product names in spoken or written descriptions
    and extracts quantity numbers preceding or following the product name."""
    if not text or not products:
        return []
    text_lower = " ".join(text.lower().split())
    matched = []
    # Longest names first, and each match is blanked out of the text, so
    # "milk powder" doesn't also count as a sale of "milk".
    for p in sorted(products, key=lambda prod: len(prod.product_name or ""), reverse=True):
        name = " ".join((p.product_name or "").lower().split())
        if not name:
            continue
        # Whole words only: "tea" must not match inside "steam". (Lookarounds
        # rather than \b, which fails for names ending in ")" or ".".)
        name_re = rf"(?<!\w){re.escape(name)}(?!\w)"
        hit = re.search(name_re, text_lower)
        if not hit:
            continue
        qty = 1
        # A number right before the name, unless it's a price ("₹50 maggi", "rs 50 maggi").
        match_pre = re.search(
            rf"(?<![\d.₹])(?<!rs)(?<!rs )(?<!rs\.)(?<!rs\. )(?<!₹ )(\d+)\s*"
            rf"(?:(?:packet|pack|item|bottle|kg|g|litre|ltr|piece|pc|box)s?\s*)?{name_re}",
            text_lower,
        )
        if match_pre:
            qty = int(match_pre.group(1))
        else:
            match_post = re.search(rf"{name_re}\s*(?:x|quantity|qty)?\s*(\d+)(?!\s*(?:rs|₹|rupee))", text_lower)
            if match_post:
                qty = int(match_post.group(1))
        qty = min(max(qty, 1), MAX_MATCHED_QTY)
        matched.append({
            "product_id": str(p.id),
            "product_name": p.product_name,
            "quantity": qty,
            "current_stock": p.stock_quantity
        })
        text_lower = text_lower[:hit.start()] + " " * (hit.end() - hit.start()) + text_lower[hit.end():]
    return matched


def _collect_deductions(items) -> dict[uuid.UUID, int]:
    """Merges explicit deduct_items (validated DeductItem models) or
    auto-matched dicts into {product_id: positive int quantity}."""
    totals: dict[uuid.UUID, int] = {}
    for item in items or []:
        pid = item.product_id if hasattr(item, "product_id") else item.get("product_id")
        qty = item.quantity if hasattr(item, "quantity") else item.get("quantity", 1)
        try:
            pid = pid if isinstance(pid, uuid.UUID) else uuid.UUID(str(pid))
            qty = int(qty)
        except (TypeError, ValueError):
            continue
        if qty > 0:
            totals[pid] = totals.get(pid, 0) + qty
    return totals


@router.post("/log", response_model=LogTransactionResponse)
async def log_transaction_with_non_user(payload: PendingTransactionCreate, background_tasks: BackgroundTasks,
                                        user: User = Depends(get_current_user)):
    """Fallback C: an app user logs a transaction against a phone number."""
    if payload.counterparty_phone == user.phone_number:
        raise HTTPException(status_code=400, detail="You can't log a sale against your own number")

    existing_user = await User.find_one(User.phone_number == payload.counterparty_phone, User.is_verified == True)  # noqa: E712

    # Immediately record INCOME for the seller so it appears on their Sales Track
    income_entry = LedgerEntry(
        user_id=user.id,
        type=LedgerType.INCOME,
        source=LedgerSource.MANUAL,
        amount=payload.amount,
        description=payload.description or "Cash sale",
        counterparty_name=payload.counterparty_name,
        counterparty_phone=payload.counterparty_phone,
    )
    await income_entry.insert()

    # Deduct sold items from the seller's own catalog (atomic, never below 0,
    # and only products that belong to this seller's shop).
    shop = await Shop.find_one(Shop.owner_id == user.id)
    if shop:
        items_to_deduct = payload.deduct_items
        if not items_to_deduct and payload.description:
            seller_products = await Product.find(Product.shop_id == shop.id, Product.status == ProductStatus.ACTIVE).to_list()
            items_to_deduct = match_products_in_text(payload.description, seller_products)
        for product_id, qty in _collect_deductions(items_to_deduct).items():
            await deduct_stock(product_id, qty, shop_id=shop.id)

    if existing_user:
        expense_entry = LedgerEntry(
            user_id=existing_user.id,
            type=LedgerType.EXPENSE,
            source=LedgerSource.MANUAL,
            amount=payload.amount,
            description=payload.description,
            counterparty_name=user.name,
            counterparty_phone=user.phone_number,
        )
        await expense_entry.insert()
        return LogTransactionResponse(status="recorded")

    record = PendingTransaction(initiator_user_id=user.id, **payload.model_dump(exclude={"deduct_items"}))
    record.status = ShadowStatus.INVITED
    await record.insert()

    # Tell the app whether an invite is really on its way, so it doesn't
    # claim "invite sent" when WhatsApp isn't set up. The send itself runs
    # after the response (never raises); the record is matched to the
    # customer whenever they sign up with this number, invite or not.
    invite_queued = is_whatsapp_configured()
    if invite_queued:
        background_tasks.add_task(
            send_shadow_invite_task, record.counterparty_phone, user.name or "Someone", float(record.amount)
        )
    return LogTransactionResponse(status="pending_invite", pending_transaction=record, invite_queued=invite_queued)


@router.post("/parse-voice", dependencies=[Depends(ai_limit_per_user)])
async def parse_voice_sale(
    audio: UploadFile = File(None),
    transcript: str = Form(None),
    user: User = Depends(get_current_user),
):
    """Voice-assisted Cash Sale parser."""
    final_transcript = (transcript or "")[:2000]
    if audio is not None and not final_transcript.strip():
        audio_bytes, filename = await read_audio_upload(audio)
        final_transcript = await transcribe_audio(audio_bytes, filename=filename)

    if not final_transcript.strip():
        return {"transcript": "", "parsed": {"counterparty_phone": "", "counterparty_name": "", "amount": "", "description": "", "matched_items": []}}

    parsed = await parse_voice_sale_log(final_transcript)
    description = str(parsed.get("description") or final_transcript or "Store purchase")

    matched_items = []
    shop = await Shop.find_one(Shop.owner_id == user.id)
    if shop:
        active_products = await Product.find(Product.shop_id == shop.id, Product.status == ProductStatus.ACTIVE).to_list()
        matched_items = match_products_in_text(description + " " + final_transcript, active_products)

    return {
        "transcript": final_transcript,
        "parsed": {
            "counterparty_phone": str(parsed.get("counterparty_phone") or ""),
            "counterparty_name": str(parsed.get("counterparty_name") or ""),
            "amount": parsed.get("amount") or "",
            "description": description,
            "matched_items": matched_items
        },
        "ai_call_id": str(ai_context.last_call_id()) if ai_context.last_call_id() else None,
    }
