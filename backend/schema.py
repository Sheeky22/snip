from datetime import datetime
from enum import Enum
from typing import Annotated
from uuid import UUID

from sqlmodel import SQLModel, Field
from pydantic import EmailStr, ConfigDict, StringConstraints

from models import WorkspaceRoleStatus, WorkspaceRole, User, Workspace


class UserRole(str, Enum):
    ADMIN = "admin"
    MEMBER = "member"
    COORDINATOR = "coordinator"
    VIEWER = "viewer"

class Status(str,Enum):
    INVITE_REVOKED = "invite_revoked"
    INVITED = "invited"
    ACTIVE = "active"
    DISABLE = "disabled"

class TenantSignup(SQLModel):
    company_name:str
    domain_name: str
    pwd: str
    name: str
    email: EmailStr

class TenantSignupVerify(TenantSignup):
    otp: str

class SignUpResponse(SQLModel):
    model_config = ConfigDict(from_attributes=True)

    id:UUID
    tenant_id:UUID
    name: str
    email: EmailStr
    role:UserRole
    created_at: datetime
    status:Status

class GoogleTenantSignup(SQLModel):
    handoff_token: str
    company_name: str
    domain_name: str

class JWTPayload(SQLModel):
    id: str
    tenant_id: str
    role: UserRole


class UserLogin(SQLModel):
    email: EmailStr
    pwd: str

class LoginOTPResend(SQLModel):
    challenge_id: UUID

class LoginOTPVerify(SQLModel):
    challenge_id: UUID
    otp: Annotated[str, StringConstraints(min_length=6, max_length=6, pattern=r"^\d{6}$")]

class Invite(SQLModel):
    name: str
    email: str
    role: UserRole
    invite_expiry_time:int
    note: str | None = None

class InviteRevoke(SQLModel):
    id: str

class InviteResend(SQLModel):
    id: str

class UserRoleUpdate(SQLModel):
    role: UserRole

class MagicLinkAccept(SQLModel):
    token: str
    new_password: str

class MagicLinkToken(SQLModel):
    token: str

class AdminPasswordReset(SQLModel):
    user_id: str

class InviteAgain(SQLModel):
    user_id: str
    invite_expiry_time: int
    note: str | None = None

class OTPPasswordReset(SQLModel):
    email: EmailStr
    otp: str
    new_password: str

class ChangePassword(SQLModel):
    newPwd:str

class UserProfile(SQLModel):
    name: str
    email: EmailStr
    companyName:str
    domainName: str
    role: UserRole
    status: Status

class OtpRequest(SQLModel):
    email: EmailStr

class OTPVerify(SQLModel):
    email: EmailStr
    otp: str

class Member(SQLModel):
    user_id: UUID
    role:WorkspaceRole

class AddMember(SQLModel):
    member:list[Member] = Field(default_factory=list)

class CreateWorkspace(AddMember):
    name: str
    description: str = ""

class UpdateWorkspace(SQLModel):
    name: str
    description: str = ""

class LinkCreate(SQLModel):
    workspace_id: UUID
    destination_url: str
    max_clicks_per_min: int = Field(gt=0)
    expires_at: datetime | None = None

class LinkUpdate(SQLModel):
    destination_url: str

class LinkShareCreate(SQLModel):
    user_ids: list[UUID]
    expires_at: datetime


class ReportCreate(SQLModel):
    workspace_id: UUID
    start_at: datetime
    end_at: datetime
    format: str
    email_notification: bool = False


class NotificationPreferenceUpdate(SQLModel):
    event_type: str
    in_app: bool
    email: bool
