from pydantic import BaseModel
from app.models.user import UserRole


class OTPRequest(BaseModel):
    phone_number: str
    role: UserRole
    email: str | None = None


class OTPVerify(BaseModel):
    phone_number: str
    otp: str
    email: str | None = None


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
