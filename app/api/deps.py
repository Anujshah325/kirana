import uuid
from fastapi import Depends, HTTPException
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from app.core.database import get_db_session
from app.core.security import decode_access_token
from app.models.user import User, UserRole

_bearer = HTTPBearer()


async def get_db():
    """Deprecated: Beanie manages collection connections globally.
    Retained to avoid breaking routes until db parameters are completely pruned."""
    async for session in get_db_session():
        yield session


async def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(_bearer),
) -> User:
    payload = decode_access_token(credentials.credentials)
    if not payload or "sub" not in payload:
        raise HTTPException(status_code=401, detail="Invalid or expired token")
    try:
        user_id = uuid.UUID(payload["sub"])
    except (ValueError, TypeError):
        raise HTTPException(status_code=401, detail="Invalid token subject format")
    user = await User.find_one(User.id == user_id)
    if not user:
        raise HTTPException(status_code=401, detail="User not found")
    if user.is_blocked:
        # 401 (not 403) so the apps drop the token and return to login,
        # where requesting a code shows the "blocked" message.
        raise HTTPException(status_code=401, detail=BLOCKED_MESSAGE)
    return user


BLOCKED_MESSAGE = "This account has been blocked. Please contact support."


async def get_current_admin(user: User = Depends(get_current_user)) -> User:
    # Both checks: the account is an admin account AND its number is still
    # listed in ADMIN_PHONES (removing a number revokes access at once).
    from app.core.config import settings
    if user.role != UserRole.ADMIN or user.phone_number not in settings.admin_phone_set():
        raise HTTPException(status_code=403, detail="Admin access required")
    return user


async def get_current_seller(user: User = Depends(get_current_user)) -> User:
    if user.role != UserRole.SELLER:
        raise HTTPException(status_code=403, detail="Seller access required")
    return user


async def get_current_buyer(user: User = Depends(get_current_user)) -> User:
    if user.role != UserRole.BUYER:
        raise HTTPException(status_code=403, detail="Buyer access required")
    return user
