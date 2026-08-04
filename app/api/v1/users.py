import uuid
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from app.api.deps import get_db, get_current_user
from app.models.user import User
from app.schemas.user import UserRead, UserUpdate, UserQRResponse, UserPublicRead
from app.services.qr_service import generate_qr_token, generate_qr_image_base64, decode_qr_token

router = APIRouter()


@router.get("/me", response_model=UserRead)
async def get_me(user: User = Depends(get_current_user)):
    return user


@router.patch("/me", response_model=UserRead)
async def update_me(payload: UserUpdate, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(user, field, value)
    await db.commit()
    await db.refresh(user)
    return user


@router.get("/me/qr", response_model=UserQRResponse)
async def get_my_qr(user: User = Depends(get_current_user)):
    """Module 1's Buyer QR Code: encodes this person's profile ID so a
    seller can scan it to identify them — for order pickup or tagging a
    cash sale — without asking their phone number out loud."""
    token = generate_qr_token(user.id, "user")
    return UserQRResponse(qr_token=token, qr_image_base64=generate_qr_image_base64(token))


@router.get("/by-qr/{token}", response_model=UserPublicRead)
async def get_user_by_qr(token: str, requester: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """Resolves a scanned identity QR back to a name + phone number.
    Requires the scanner to be logged in (not fully anonymous), even
    though the primary use case — a seller scanning a buyer — doesn't
    need any ownership check, unlike shop/order/catalog endpoints."""
    payload = decode_qr_token(token)
    if not payload or payload.get("type") != "user":
        raise HTTPException(status_code=400, detail="Invalid QR code")
    user = await db.get(User, uuid.UUID(payload["id"]))
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    return user
