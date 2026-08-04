from fastapi import APIRouter, Depends, UploadFile, File
from sqlalchemy.ext.asyncio import AsyncSession
from app.api.deps import get_db, get_current_user
from app.models.user import User
from app.models.ledger import LedgerEntry, LedgerType, LedgerSource
from app.schemas.fallbacks import VoiceLogResponse, BillOCRResponse
from app.services.speech_service import transcribe_audio, parse_voice_log
from app.services.ocr_service import parse_bill_image

router = APIRouter()


@router.post("/voice-log", response_model=VoiceLogResponse)
async def voice_assisted_log(audio: UploadFile = File(...), user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """Fallback A: 'Bought vegetables for 120 rupees' -> logged directly
    to the user's personal tracker."""
    audio_bytes = await audio.read()
    transcript = await transcribe_audio(audio_bytes, filename=audio.filename or "audio.wav")
    parsed = await parse_voice_log(transcript)

    db.add(LedgerEntry(
        user_id=user.id, type=LedgerType.EXPENSE, source=LedgerSource.VOICE_LOG,
        amount=parsed["amount"], category=parsed["category"], description=parsed["description"],
    ))
    await db.commit()
    return VoiceLogResponse(**parsed)


@router.post("/bill-ocr", response_model=BillOCRResponse)
async def scan_paper_bill(image: UploadFile = File(...), user: User = Depends(get_current_user)):
    """Fallback B: photo of a handwritten pad bill -> parsed line items.
    Nothing is committed to the ledger here — the buyer verifies the
    parsed result client-side, then confirms via POST /ledger/manual
    (one call per corrected line item, or extend this with a bulk-
    confirm endpoint if you want a single commit call instead)."""
    image_bytes = await image.read()
    parsed = await parse_bill_image(image_bytes, image.content_type or "image/jpeg")
    return BillOCRResponse(
        line_items=parsed["line_items"],
        total_amount=parsed["total_amount"],
        raw_text=parsed["raw_text"],
    )
