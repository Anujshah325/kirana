from fastapi import Depends, HTTPException
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.database import get_db_session
from app.core.security import decode_access_token
from app.models.user import User, UserRole

_bearer = HTTPBearer()


async def get_db():
    async for session in get_db_session():
        yield session


async def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(_bearer),
    db: AsyncSession = Depends(get_db),
) -> User:
    payload = decode_access_token(credentials.credentials)
    if not payload:
        raise HTTPException(status_code=401, detail="Invalid or expired token")
    result = await db.execute(select(User).where(User.id == payload["sub"]))
    user = result.scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=401, detail="User not found")
    return user


async def get_current_seller(user: User = Depends(get_current_user)) -> User:
    if user.role != UserRole.SELLER:
        raise HTTPException(status_code=403, detail="Seller access required")
    return user


async def get_current_buyer(user: User = Depends(get_current_user)) -> User:
    if user.role != UserRole.BUYER:
        raise HTTPException(status_code=403, detail="Buyer access required")
    return user
