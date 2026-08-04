import uuid
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File
from sqlalchemy.ext.asyncio import AsyncSession
from app.api.deps import get_db
from app.models.prospect import ShopProspect
from app.schemas.prospect import ProspectRead, ProspectUpdate
from app.services.vision_ai_service import extract_shop_banner
from app.services.storage_service import upload_banner_image, upload_payment_qr_image
from app.services.speech_service import transcribe_audio, parse_voice_prospect

router = APIRouter()


@router.post("", response_model=ProspectRead)
async def create_prospect(
    payload: ProspectUpdate,
    db: AsyncSession = Depends(get_db),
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
    db.add(prospect)
    await db.commit()
    await db.refresh(prospect)
    return prospect


@router.post("/scan-banner", response_model=ProspectRead)
async def scan_banner(
    image: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
):
    """Called before OTP login when field reps capture a store signboard or banner photo."""
    content_type = image.content_type or "image/jpeg"
    image_bytes = await image.read()

    # Call NVIDIA NIM vision model to extract merchant details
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
    db.add(prospect)
    await db.commit()
    await db.refresh(prospect)
    return prospect


@router.post("/scan-voice", response_model=ProspectRead)
async def scan_voice(
    audio: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
):
    """Called before OTP login when shopkeeper or sales agent dictates store details."""
    audio_bytes = await audio.read()
    filename = audio.filename or "recording.webm"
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
    db.add(prospect)
    await db.commit()
    await db.refresh(prospect)
    return prospect


@router.post("/{prospect_id}/upload-qr", response_model=ProspectRead)
async def upload_prospect_qr(
    prospect_id: uuid.UUID,
    image: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
):
    """Upload existing payment QR (UPI/GPay/PhonePe sticker) for a prospect."""
    prospect = await db.get(ShopProspect, prospect_id)
    if not prospect:
        raise HTTPException(status_code=404, detail="Prospect not found")
    content_type = image.content_type or "image/jpeg"
    image_bytes = await image.read()
    qr_url = await upload_payment_qr_image(image_bytes, content_type)
    prospect.payment_qr_url = qr_url
    await db.commit()
    await db.refresh(prospect)
    return prospect


@router.get("/{prospect_id}", response_model=ProspectRead)
async def get_prospect(prospect_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    prospect = await db.get(ShopProspect, prospect_id)
    if not prospect:
        raise HTTPException(status_code=404, detail="Prospect not found")
    return prospect


@router.patch("/{prospect_id}", response_model=ProspectRead)
async def update_prospect(
    prospect_id: uuid.UUID,
    payload: ProspectUpdate,
    db: AsyncSession = Depends(get_db),
):
    """Allows field agents to perform manual verification and editing of OCR results."""
    prospect = await db.get(ShopProspect, prospect_id)
    if not prospect:
        raise HTTPException(status_code=404, detail="Prospect not found")

    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(prospect, field, value)

    await db.commit()
    await db.refresh(prospect)
    return prospect

