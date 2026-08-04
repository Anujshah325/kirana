from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.api.deps import get_db
from app.models.user import User
from app.schemas.auth import OTPRequest, OTPVerify, TokenResponse
from app.services.auth_service import request_otp, verify_otp
from app.core.security import create_access_token
from app.workers.reconciliation_tasks import claim_pending_transactions_task

router = APIRouter()


@router.post("/otp/request")
async def request_otp_endpoint(payload: OTPRequest, db: AsyncSession = Depends(get_db)):
    """Creates a stub profile on first contact (role is captured here so
    /users/me can be completed with name etc. after verification)."""
    result = await db.execute(select(User).where(User.phone_number == payload.phone_number))
    user = result.scalar_one_or_none()
    if user is None:
        user = User(phone_number=payload.phone_number, role=payload.role)
        db.add(user)
        await db.commit()

    sent = await request_otp(payload.phone_number)
    if not sent:
        raise HTTPException(status_code=502, detail="Failed to send OTP — please try again")
    return {"message": "OTP sent"}


@router.post("/otp/verify", response_model=TokenResponse)
async def verify_otp_endpoint(payload: OTPVerify, db: AsyncSession = Depends(get_db)):
    if not await verify_otp(payload.phone_number, payload.otp):
        raise HTTPException(status_code=400, detail="Invalid or expired OTP")

    result = await db.execute(select(User).where(User.phone_number == payload.phone_number))
    user = result.scalar_one_or_none()
    if user is None:
        raise HTTPException(status_code=404, detail="Call /auth/otp/request first")

    if not user.is_verified:
        user.is_verified = True
        await db.commit()
        # First-time verification: reconcile any Shadow Ledger records
        # (Module 7) waiting on this phone number.
        claim_pending_transactions_task.delay(user.phone_number, str(user.id))

    token = create_access_token(subject=str(user.id), role=user.role.value)
    return TokenResponse(access_token=token)
