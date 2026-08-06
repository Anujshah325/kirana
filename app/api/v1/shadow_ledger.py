import re
import uuid
from fastapi import APIRouter, Depends, UploadFile, File, Form
from app.api.deps import get_current_user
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
        if re.search(rf"\b{re.escape(name)}\b", text_lower) or name in text_lower:
            qty = 1
            match_pre = re.search(rf"(\d+)\s*(?:(?:packet|pack|item|bottle|kg|g|litre|ltr|piece|pc|box)(?:s)?)?\s*{re.escape(name)}", text_lower)
            if match_pre:
                qty = int(match_pre.group(1))
            else:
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
async def log_transaction_with_non_user(payload: PendingTransactionCreate, user: User = Depends(get_current_user)):
    """Fallback C: an app user logs a transaction against a phone number."""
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

    # Perform Atomic Catalog Stock Deduction if seller has a store with matching products
    shop = await Shop.find_one(Shop.owner_id == user.id)
    if shop:
        items_to_deduct = payload.deduct_items
        if not items_to_deduct and payload.description:
            seller_products = await Product.find(Product.shop_id == shop.id, Product.status == ProductStatus.ACTIVE).to_list()
            items_to_deduct = match_products_in_text(payload.description, seller_products)

        if items_to_deduct:
            for item in items_to_deduct:
                pid = item.get("product_id")
                qty = item.get("quantity", 1)
                if pid and qty > 0:
                    try:
                        target_id = uuid.UUID(pid) if isinstance(pid, str) else pid
                    except (ValueError, TypeError):
                        continue
                    product = await Product.find_one(Product.id == target_id)
                    if product and product.shop_id == shop.id:
                        product.stock_quantity = max(0, product.stock_quantity - qty)
                        if product.stock_quantity == 0:
                            product.status = ProductStatus.OUT_OF_STOCK
                        await product.save()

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
    await record.insert()

    send_shadow_invite_task.delay(record.counterparty_phone, user.name or "Someone", float(record.amount))
    record.status = ShadowStatus.INVITED
    await record.save()
    return LogTransactionResponse(status="pending_invite", pending_transaction=record)


@router.post("/parse-voice")
async def parse_voice_sale(
    audio: UploadFile = File(None),
    transcript: str = Form(None),
    user: User = Depends(get_current_user),
):
    """Voice-assisted Cash Sale parser."""
    final_transcript = transcript or ""
    if audio is not None and not final_transcript:
        audio_bytes = await audio.read()
        final_transcript = await transcribe_audio(audio_bytes, filename=audio.filename or "audio.wav")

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
        }
    }
