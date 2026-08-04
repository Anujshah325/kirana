import re
from fastapi import APIRouter, Depends, UploadFile, File, Form
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.api.deps import get_db, get_current_user
from app.models.user import User
from app.models.shop import Shop
from app.models.catalog import Product, ProductStatus
from app.models.shadow_ledger import PendingTransaction, ShadowStatus
from app.models.ledger import LedgerEntry, LedgerType, LedgerSource
from app.schemas.shadow_ledger import PendingTransactionCreate, LogTransactionResponse
from app.workers.whatsapp_tasks import send_shadow_invite_task
from app.services.speech_service import transcribe_audio, parse_voice_sale_log

router = APIRouter()


def match_products_in_text(text: str | None, products: list[Product]) -> list[dict]:
    """Matches catalog product names in spoken or written descriptions
    and extracts quantity numbers preceding or following the product name."""
    if not text or not products:
        return []
    text_lower = text.lower()
    matched = []
    for p in products:
        name = p.product_name.lower().strip()
        if not name:
            continue
        # Check if product title (or significant word) appears in text
        if re.search(rf"\b{re.escape(name)}\b", text_lower) or name in text_lower:
            qty = 1
            # Check for quantity preceding item (e.g., '2 packets milk', '2x bread', '3 parle-g')
            match_pre = re.search(rf"(\d+)\s*(?:(?:packet|pack|item|bottle|kg|g|litre|ltr|piece|pc|box)(?:s)?)?\s*{re.escape(name)}", text_lower)
            if match_pre:
                qty = int(match_pre.group(1))
            else:
                # Check for quantity following item (e.g., 'milk x 2', 'bread qty 3')
                match_post = re.search(rf"{re.escape(name)}\s*(?:x|quantity|qty)?\s*(\d+)", text_lower)
                if match_post:
                    qty = int(match_post.group(1))
            matched.append({
                "product_id": str(p.id),
                "product_name": p.product_name,
                "quantity": qty,
                "current_stock": p.stock_quantity
            })
    return matched


@router.post("/log", response_model=LogTransactionResponse)
async def log_transaction_with_non_user(payload: PendingTransactionCreate, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """Fallback C: an app user logs a transaction against a phone
    number — typically a seller scanning a buyer's QR (or typing their
    number) to log a cash sale. Automatically matches items to reduce catalog stock."""
    result = await db.execute(
        select(User).where(User.phone_number == payload.counterparty_phone, User.is_verified == True)  # noqa: E712
    )
    existing_user = result.scalar_one_or_none()

    # Immediately record INCOME for the seller so it appears on their Sales Track
    db.add(LedgerEntry(
        user_id=user.id,
        type=LedgerType.INCOME,
        source=LedgerSource.MANUAL,
        amount=payload.amount,
        description=payload.description or "Cash sale",
        counterparty_name=payload.counterparty_name,
        counterparty_phone=payload.counterparty_phone,
    ))

    # Perform Atomic Catalog Stock Deduction if seller has a store with matching products
    shop_result = await db.execute(select(Shop).where(Shop.owner_id == user.id))
    shop = shop_result.scalar_one_or_none()
    if shop:
        items_to_deduct = payload.deduct_items
        if not items_to_deduct and payload.description:
            prod_result = await db.execute(select(Product).where(Product.shop_id == shop.id, Product.status == ProductStatus.ACTIVE))
            seller_products = prod_result.scalars().all()
            items_to_deduct = match_products_in_text(payload.description, seller_products)

        if items_to_deduct:
            for item in items_to_deduct:
                pid = item.get("product_id")
                qty = item.get("quantity", 1)
                if pid and qty > 0:
                    product = await db.get(Product, pid, with_for_update=True)
                    if product and product.shop_id == shop.id:
                        product.stock_quantity = max(0, product.stock_quantity - qty)
                        if product.stock_quantity == 0:
                            product.status = ProductStatus.OUT_OF_STOCK

    if existing_user:
        db.add(LedgerEntry(
            user_id=existing_user.id,
            type=LedgerType.EXPENSE,
            source=LedgerSource.MANUAL,
            amount=payload.amount,
            description=payload.description,
            counterparty_name=user.name,
            counterparty_phone=user.phone_number,
        ))
        await db.commit()
        return LogTransactionResponse(status="recorded")

    # Exclude instructional deduct_items from database insertion
    record = PendingTransaction(initiator_user_id=user.id, **payload.model_dump(exclude={"deduct_items"}))
    db.add(record)
    await db.commit()
    await db.refresh(record)

    send_shadow_invite_task.delay(record.counterparty_phone, user.name or "Someone", float(record.amount))
    record.status = ShadowStatus.INVITED
    await db.commit()
    await db.refresh(record)
    return LogTransactionResponse(status="pending_invite", pending_transaction=record)


@router.post("/parse-voice")
async def parse_voice_sale(
    audio: UploadFile = File(None),
    transcript: str = Form(None),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """Voice-assisted Cash Sale parser: transcribes audio via Whisper (or takes browser speech transcript),
    extracts structured fields via Llama, identifies any matching store inventory products for automatic
    stock deduction, and returns everything for seller review without modifying the database yet."""
    final_transcript = transcript or ""
    if audio is not None and not final_transcript:
        audio_bytes = await audio.read()
        final_transcript = await transcribe_audio(audio_bytes, filename=audio.filename or "audio.wav")

    if not final_transcript.strip():
        return {"transcript": "", "parsed": {"counterparty_phone": "", "counterparty_name": "", "amount": "", "description": "", "matched_items": []}}

    parsed = await parse_voice_sale_log(final_transcript)
    description = str(parsed.get("description") or final_transcript or "Store purchase")

    # Check seller's catalog for any inventory item matches
    matched_items = []
    shop_result = await db.execute(select(Shop).where(Shop.owner_id == user.id))
    shop = shop_result.scalar_one_or_none()
    if shop:
        prod_result = await db.execute(select(Product).where(Product.shop_id == shop.id, Product.status == ProductStatus.ACTIVE))
        active_products = prod_result.scalars().all()
        matched_items = match_products_in_text(description + " " + final_transcript, active_products)

    return {
        "transcript": final_transcript,
        "parsed": {
            "counterparty_phone": str(parsed.get("counterparty_phone") or ""),
            "counterparty_name": str(parsed.get("counterparty_name") or ""),
            "amount": parsed.get("amount") or "",
            "description": description,
            "matched_items": matched_items
        }
    }
