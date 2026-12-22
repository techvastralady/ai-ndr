import uuid

from pydantic import BaseModel, EmailStr, Field

from app.schemas.common import ORMModel


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=256)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"  # noqa: S105 - OAuth token type, not a secret
    expires_in: int


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(max_length=256)
    new_password: str = Field(max_length=256)


class MembershipOut(BaseModel):
    brand_id: uuid.UUID
    brand_name: str
    brand_slug: str
    role: str | None
    permissions: list[str]


class MeResponse(ORMModel):
    id: uuid.UUID
    email: str
    full_name: str
    is_super_admin: bool
    brands: list[MembershipOut]
