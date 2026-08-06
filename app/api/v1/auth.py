from fastapi import APIRouter, HTTPException, BackgroundTasks
from app.models.user import User
from app.schemas.auth import OTPRequest, OTPVerify, TokenResponse
from app.services.auth_service import request_otp, verify_otp
from app.core.security import create_access_token
from app.workers.reconciliation_tasks import _reconcile

router = APIRouter()


@router.post("/otp/request")
async def request_otp_endpoint(payload: OTPRequest):
    """Creates a stub profile on first contact (role is captured here so
    /users/me can be completed with name etc. after verification)."""
    user = await User.find_one(User.phone_number == payload.phone_number)
    if user is None:
        user = User(phone_number=payload.phone_number, email=payload.email, role=payload.role)
        await user.insert()
    elif payload.email and user.email != payload.email:
        user.email = payload.email
        await user.save()

    sent = await request_otp(payload.phone_number, payload.email)
    if not sent:
        raise HTTPException(status_code=502, detail="Failed to send OTP — please try again")
    return {"message": "OTP sent"}


@router.post("/otp/verify", response_model=TokenResponse)
async def verify_otp_endpoint(payload: OTPVerify, background_tasks: BackgroundTasks):
    if not await verify_otp(payload.phone_number, payload.otp):
        raise HTTPException(status_code=400, detail="Invalid or expired OTP")

    user = await User.find_one(User.phone_number == payload.phone_number)
    if user is None:
        raise HTTPException(status_code=404, detail="Call /auth/otp/request first")

    if not user.is_verified:
        user.is_verified = True
        await user.save()
        # First-time verification: reconcile any Shadow Ledger records
        # (Module 7) waiting on this phone number.
        # Uses FastAPI BackgroundTasks instead of Celery — runs in the same
        # process after the response is sent, no Redis/broker needed.
        background_tasks.add_task(_reconcile, user.phone_number, user.id)

    token = create_access_token(subject=str(user.id), role=user.role.value)
    return TokenResponse(access_token=token)
