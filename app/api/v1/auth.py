from fastapi import APIRouter, HTTPException, BackgroundTasks, Request
from pymongo.errors import DuplicateKeyError
from app.core import rate_limit
from app.core.config import settings
from app.api.deps import BLOCKED_MESSAGE
from app.models.user import User, UserRole
from app.schemas.auth import OTPRequest, OTPVerify, TokenResponse
from app.services.auth_service import request_otp, verify_otp
from app.core.security import create_access_token
from app.workers.reconciliation_tasks import _reconcile

router = APIRouter()

EMAIL_REQUIRED = "Enter your email address to receive your login code."
NO_EMAIL_ON_FILE = ("This account has no email address for login codes. "
                    "Please contact support to add one.")


@router.post("/otp/request")
async def request_otp_endpoint(payload: OTPRequest, request: Request):
    """Creates a stub profile on first contact (role is captured here so
    /users/me can be completed with name etc. after verification)."""
    # Before any DB write, so one address can't mass-create stub accounts.
    await rate_limit.hit(
        f"otp_req:ip:{rate_limit.client_ip(request)}", settings.OTP_REQUESTS_PER_IP_PER_HOUR, 3600,
        "Too many login attempts from this network. Please try again later.",
    )
    # Checked before anything is created, so the admin login can't be used
    # to make accounts or to probe which numbers are admins' (same reply).
    if payload.role == UserRole.ADMIN and payload.phone_number not in settings.admin_phone_set():
        raise HTTPException(status_code=403, detail="This number doesn't have admin access.")
    email_only = settings.OTP_DELIVERY == "email"
    # Also before anything is created: without an email the code can't be
    # delivered, and a stub account would be left behind.
    if email_only and not payload.email:
        raise HTTPException(status_code=422, detail=EMAIL_REQUIRED)
    user = await User.find_one(User.phone_number == payload.phone_number)
    if user is not None and user.is_blocked:
        raise HTTPException(status_code=403, detail=BLOCKED_MESSAGE)
    created_now = False
    if user is None:
        try:
            user = User(phone_number=payload.phone_number, email=payload.email, role=payload.role)
            await user.insert()
            created_now = True
        except DuplicateKeyError:
            # A simultaneous first request for this number created it a
            # moment ago (phone_number is unique): use that account.
            user = await User.find_one(User.phone_number == payload.phone_number)
    if user.role != payload.role:
        if user.is_verified:
            # One phone number = one account with one role. Signing in to
            # the other app would otherwise silently log in with the old
            # role (e.g. a seller in the buyer app, where ordering fails).
            other = {UserRole.SELLER: "a seller", UserRole.BUYER: "a buyer",
                     UserRole.ADMIN: "an admin"}[user.role]
            raise HTTPException(
                status_code=409,
                detail=f"This number is already registered as {other}. "
                       f"Log in as {other}, or use a different number.",
            )
        # Unverified stub (e.g. the wrong button was tapped earlier): it
        # has no data yet, so it simply takes the role asked for now.
        user.role = payload.role
        await user.save()

    if payload.email and not user.email and not user.is_verified:
        # Only a not-yet-verified stub with no email on file may have one
        # attached here. This endpoint is unauthenticated: letting it
        # overwrite an existing email would let anyone redirect the login
        # code for someone else's phone number to their own inbox.
        user.email = payload.email
        await user.save()

    target_email = user.email
    if email_only and not target_email:
        # A verified account from before email was required: the typed email
        # can't be attached here (see above), and there is no SMS.
        raise HTTPException(status_code=409, detail=NO_EMAIL_ON_FILE)
    sent = await request_otp(payload.phone_number, target_email, ip=rate_limit.client_ip(request))
    if not sent:
        if created_now and not user.is_verified:
            # Nothing was delivered: don't keep an empty account for it.
            await user.delete()
        raise HTTPException(status_code=502, detail="Failed to send OTP — please try again")
    # Tell the app where the code actually went (masked): for an existing
    # account it's the email on file, not necessarily the one just typed.
    if target_email:
        return {"message": "OTP sent", "channel": "email", "destination": _mask_email(target_email)}
    return {"message": "OTP sent", "channel": "sms", "destination": _mask_phone(payload.phone_number)}


def _mask_email(email: str) -> str:
    local, _, domain = email.partition("@")
    return f"{local[:2]}***@{domain}" if domain else "***"


def _mask_phone(phone: str) -> str:
    return f"******{phone[-4:]}"


@router.post("/otp/verify", response_model=TokenResponse)
async def verify_otp_endpoint(payload: OTPVerify, background_tasks: BackgroundTasks, request: Request):
    # Wrong guesses per number are already capped (the code is burned after
    # OTP_MAX_ATTEMPTS); this caps guessing across many numbers from one address.
    await rate_limit.hit(
        f"otp_verify:ip:{rate_limit.client_ip(request)}", settings.OTP_VERIFY_PER_IP_PER_15MIN, 900,
        "Too many attempts. Please wait a few minutes and try again.",
    )
    if not await verify_otp(payload.phone_number, payload.otp):
        raise HTTPException(status_code=400, detail="Invalid or expired OTP")

    user = await User.find_one(User.phone_number == payload.phone_number)
    if user is None:
        raise HTTPException(status_code=404, detail="Call /auth/otp/request first")
    if user.is_blocked:
        raise HTTPException(status_code=403, detail=BLOCKED_MESSAGE)
    if user.role == UserRole.ADMIN and user.phone_number not in settings.admin_phone_set():
        raise HTTPException(status_code=403, detail="This number doesn't have admin access.")

    if not user.is_verified:
        user.is_verified = True
        await user.save()
        # First-time verification: reconcile any Shadow Ledger records
        # (Module 7) waiting on this phone number. Runs in-process after
        # the response is sent (FastAPI BackgroundTasks, no broker needed).
        background_tasks.add_task(_reconcile, user.phone_number, user.id)

    token = create_access_token(subject=str(user.id), role=user.role.value)
    return TokenResponse(access_token=token)
