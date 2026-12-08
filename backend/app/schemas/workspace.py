import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from app.models.enums import Role


class WorkspaceCreate(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    organization_id: uuid.UUID | None = None  # optional if the caller has exactly one organization


class WorkspaceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    name: str
    description: str | None
    created_at: datetime
    my_role: Role
    require_mfa: bool = False


class MemberAdd(BaseModel):
    email: EmailStr
    role: Role = Role.MEMBER


class MemberUpdate(BaseModel):
    role: Role


class MemberOut(BaseModel):
    user_id: uuid.UUID
    email: EmailStr
    full_name: str
    role: Role
    # Only revealed to owners (who can reset it); None for everyone else.
    mfa_enabled: bool | None = None


class SecurityPolicyUpdate(BaseModel):
    require_mfa: bool


class SecurityPolicyOut(BaseModel):
    require_mfa: bool
    # Members who will be blocked from this organization until they enrol (0 when the policy is off).
    members_without_mfa: int
