import uuid
from datetime import datetime

from pydantic import (
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
)

from app.models.enums import (
    Role,
)


class _Strict(BaseModel):
    # Unknown fields are rejected -- notably this is what turns a stray "cvv" into a 422
    # instead of silently accepting sensitive authentication data, and blocks mass assignment.
    model_config = ConfigDict(extra="forbid")


class _Out(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# --- auth ---------------------------------------------------------------------------------
class RegisterRequest(_Strict):
    email: EmailStr
    password: str = Field(min_length=12, max_length=128)
    merchant_name: str = Field(min_length=1, max_length=200)


class UserOut(_Out):
    id: uuid.UUID
    email: EmailStr
    role: Role
    merchant_id: uuid.UUID | None
    is_active: bool
    created_at: datetime


class TokenPair(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int = Field(description="Access token lifetime in seconds")


class RefreshRequest(_Strict):
    refresh_token: str


class UserUpdate(_Strict):
    role: Role | None = None
    is_active: bool | None = None
