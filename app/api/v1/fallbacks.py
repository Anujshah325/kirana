from fastapi import APIRouter, Depends, HTTPException, UploadFile, File
from app.ai import context as ai_context
from app.core.rate_limit import ai_limit_per_user
from app.api.deps import get_current_user
from app.models.user import User
from app.models.ledger import LedgerEntry, LedgerType, LedgerSource
from app.schemas.fallbacks import VoiceLogResponse, BillOCRResponse
from app.services.speech_service import transcribe_audio, parse_voice_log
from app.services.ocr_service import parse_bill_image
from app.services.storage_service import read_audio_upload, read_image_upload

router = APIRouter()


@router.post("/voice-log", response_model=VoiceLogResponse, dependencies=[Depends(ai_limit_per_user)])
async def voice_assisted_log(audio: UploadFile = File(...), user: User = Depends(get_current_user)):
    """Fallback A: 'Bought vegetables for 120 rupees' -> logged directly
    to the user's personal tracker."""
    audio_bytes, filename = await read_audio_upload(audio)
    transcript = await transcribe_audio(audio_bytes, filename=filename)
    parsed = await parse_voice_log(transcript)

    if parsed["amount"] <= 0:
        # Nothing to log — don't put a Rs 0 (or negative) entry in the ledger.
        raise HTTPException(
            status_code=422,
            detail="Couldn't hear an amount in that recording — please say how much you spent and try again",
        )

    entry = LedgerEntry(
        user_id=user.id, type=LedgerType.EXPENSE, source=LedgerSource.VOICE_LOG,
        amount=parsed["amount"], category=parsed["category"], description=parsed["description"],
    )
    await entry.insert()
    return VoiceLogResponse(**parsed, ai_call_id=ai_context.last_call_id())


@router.post("/bill-ocr", response_model=BillOCRResponse, dependencies=[Depends(ai_limit_per_user)])
async def scan_paper_bill(image: UploadFile = File(...), user: User = Depends(get_current_user)):
    """Fallback B: photo of a handwritten pad bill -> parsed line items."""
    image_bytes, content_type = await read_image_upload(image)
    parsed = await parse_bill_image(image_bytes, content_type)
    return BillOCRResponse(
        line_items=parsed["line_items"],
        total_amount=parsed["total_amount"],
        raw_text=parsed["raw_text"],
        ai_call_id=ai_context.last_call_id(),
    )
