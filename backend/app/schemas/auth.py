import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints

from app.domain.phone import normalize_tz_phone

TzPhone = Annotated[str, AfterValidator(normalize_tz_phone)]
FullName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=120)]
Password = Annotated[str, StringConstraints(min_length=8, max_length=128)]
SelfServiceRole = Literal["tenant", "landlord", "chama_member"]


class RegisterIn(BaseModel):
    full_name: FullName
    phone: TzPhone
    password: Password
    role: SelfServiceRole


class LoginIn(BaseModel):
    # Not validated as a phone here: any failure must return the same generic 401.
    phone: str = Field(max_length=32)
    password: str = Field(max_length=128)


class TokenOut(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"  # noqa: S105 (not a secret)
    expires_in: int


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    full_name: str
    phone: str = Field(validation_alias="phone_e164")
    roles: list[str]
    is_active: bool
    created_at: datetime
