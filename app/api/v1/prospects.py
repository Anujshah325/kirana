import uuid
from fastapi import Depends, APIRouter, HTTPException, UploadFile, File
from app.ai import context as ai_context
from app.core.rate_limit import ai_limit_per_ip
from app.models.prospect import ShopProspect
from app.schemas.prospect import ProspectRead, ProspectUpdate
from app.services.vision_ai_service import extract_shop_banner
from app.services.storage_service import (
    read_audio_upload, read_image_upload, upload_banner_image, upload_payment_qr_image,
)
from app.utils.time import utcnow
from app.services.speech_service import transcribe_audio, parse_voice_prospect

router = APIRouter()


@router.post("", response_model=ProspectRead)
async def create_prospect(
    payload: ProspectUpdate,
):
    """Create a prospect directly without scanning (e.g. manual entry or initial placeholder for QR upload)."""
    prospect = ShopProspect(
        shop_name=payload.shop_name or "My Smart Store",
        address=payload.address,
        phone_number=payload.phone_number,
        gst_number=payload.gst_number,
        payment_qr_url=payload.payment_qr_url,
        notes=payload.notes,
        status="DRAFT",
    )
    await prospect.insert()
    return prospect


@router.post("/scan-banner", response_model=ProspectRead, dependencies=[Depends(ai_limit_per_ip)])
async def scan_banner(
    image: UploadFile = File(...),
):
    """Called before OTP login when field reps capture a store signboard or banner photo."""
    image_bytes, content_type = await read_image_upload(image)

    # Call the Bedrock vision model to extract merchant details
    extracted = await extract_shop_banner(image_bytes, content_type)
    image_url = await upload_banner_image(image_bytes, content_type)

    prospect = ShopProspect(
        shop_name=extracted.get("shop_name") or "Unnamed Store",
        address=extracted.get("address"),
        phone_number=extracted.get("phone_number"),
        gst_number=extracted.get("gst_number"),
        banner_image_url=image_url,
        status="DRAFT",
    )
    await prospect.insert()
    return ProspectRead.model_validate(prospect).model_copy(update={"ai_call_id": ai_context.last_call_id()})


@router.post("/scan-voice", response_model=ProspectRead, dependencies=[Depends(ai_limit_per_ip)])
async def scan_voice(
    audio: UploadFile = File(...),
):
    """Called before OTP login when shopkeeper or sales agent dictates store details."""
    audio_bytes, filename = await read_audio_upload(audio)
    transcript = await transcribe_audio(audio_bytes, filename=filename)
    extracted = await parse_voice_prospect(transcript)

    prospect = ShopProspect(
        shop_name=extracted.get("shop_name") or "Unnamed Voice Store",
        address=extracted.get("address"),
        phone_number=extracted.get("phone_number"),
        gst_number=extracted.get("gst_number"),
        notes=transcript,
        status="DRAFT",
    )
    await prospect.insert()
    return ProspectRead.model_validate(prospect).model_copy(update={"ai_call_id": ai_context.last_call_id()})


@router.post("/{prospect_id}/upload-qr", response_model=ProspectRead)
async def upload_prospect_qr(
    prospect_id: uuid.UUID,
    image: UploadFile = File(...),
):
    """Upload existing payment QR (UPI/GPay/PhonePe sticker) for a prospect."""
    prospect = await ShopProspect.find_one(ShopProspect.id == prospect_id)
    if not prospect:
        raise HTTPException(status_code=404, detail="Prospect not found")
    if prospect.status == "CONVERTED":
        raise HTTPException(status_code=400, detail="This store is already set up; edit it from your shop profile")
    image_bytes, content_type = await read_image_upload(image)
    qr_url = await upload_payment_qr_image(image_bytes, content_type)
    prospect.payment_qr_url = qr_url
    prospect.updated_at = utcnow()
    await prospect.save()
    return prospect


@router.get("/{prospect_id}", response_model=ProspectRead)
async def get_prospect(prospect_id: uuid.UUID):
    prospect = await ShopProspect.find_one(ShopProspect.id == prospect_id)
    if not prospect:
        raise HTTPException(status_code=404, detail="Prospect not found")
    return prospect


@router.patch("/{prospect_id}", response_model=ProspectRead)
async def update_prospect(
    prospect_id: uuid.UUID,
    payload: ProspectUpdate,
):
    """Allows field agents to perform manual verification and editing of OCR results."""
    prospect = await ShopProspect.find_one(ShopProspect.id == prospect_id)
    if not prospect:
        raise HTTPException(status_code=404, detail="Prospect not found")
    if prospect.status == "CONVERTED":
        # Unauthenticated endpoint: once claimed, the prospect is frozen.
        raise HTTPException(status_code=400, detail="This store is already set up; edit it from your shop profile")

    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(prospect, field, value)
    prospect.updated_at = utcnow()
    await prospect.save()
    return prospect
