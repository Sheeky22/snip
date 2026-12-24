from datetime import datetime
from typing import Optional
from enum import Enum
from uuid import UUID, uuid4

from sqlalchemy import Column, text, DateTime, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PostgreSQLUUID
from sqlmodel import SQLModel, Field

class UserRole(str, Enum):
    ADMIN = "admin"
    MEMBER = "member"
    COORDINATOR = "coordinator"
    VIEWER = "viewer"

class Status(str,Enum):
    INVITED = "invited"
    INVITE_REVOKED = "invite_revoked"
    ACTIVE = "active"
    DISABLE = "disabled"

class OTPPurpose(str, Enum):
    LOGIN = "login"
    PASSWORD_RESET = "password_reset"
    SIGNUP = "signup"

class MagicLinkPurpose(str, Enum):
    INVITE = "invite"
    ADMIN_PASSWORD_RESET = "admin_password_reset"

class WorkspaceRole(str, Enum):
    COORDINATOR = "coordinator"
    MEMBER = "member"
    VIEWER = "viewer"

class WorkspaceRoleStatus(str, Enum):
    ACTIVE="active"
    REVOKED="revoked"

class User(SQLModel, table=True):
    __tablename__ = "users" # type: ignore
    id: UUID = Field(
        sa_column=Column(
            PostgreSQLUUID(as_uuid=True),
            primary_key=True,
            server_default=text("gen_random_uuid()")
        )
    )
    tenant_id: UUID = Field(foreign_key="tenants.id")
    email: str = Field(nullable=False,unique=True)
    name: str = Field(nullable=False)
    role: UserRole = Field(default=UserRole.MEMBER)
    hash_pwd: Optional[str] = Field(default=None, nullable=True)
    created_at: datetime = Field(
        sa_column=Column(
            DateTime(timezone=True),
            nullable=False,
            server_default=text("CURRENT_TIMESTAMP")
        )
    )
    status: Status = Field(default=Status.ACTIVE)
    invite_expiry_time: Optional[datetime] = Field(
        default=None,
        sa_column=Column(
            DateTime(timezone=True),
            nullable=True
        )
    )

class Tenants(SQLModel,table=True):
    id: UUID = Field(
        sa_column=Column(
            PostgreSQLUUID(as_uuid=True),
            primary_key=True,
            server_default=text("gen_random_uuid()")
        )
    )
    workspace_name: str = Field(nullable=False)
    domain: str = Field(nullable=False,unique=True)

class UserSessions(SQLModel,table=True):
    __tablename__ = "user_sessions"

    sid : UUID = Field(
        sa_column=Column(
            PostgreSQLUUID(as_uuid=True),
            primary_key=True,
            server_default=text("gen_random_uuid()")
        )
    )

    user_id : UUID = Field(foreign_key="users.id")
    expires_at: datetime
    created_at: datetime = Field(sa_column=Column(DateTime(timezone=True), nullable=False, server_default=text("CURRENT_TIMESTAMP")))
    revoked_at: Optional[datetime] = Field(default=None, sa_column=Column(DateTime(timezone=True), nullable=True))
    last_refreshed: datetime



class OTPChallenge(SQLModel, table=True):
    id: UUID = Field(default_factory=uuid4, primary_key=True)
    user_id: UUID | None = Field(default=None, foreign_key="users.id", index=True)
    email: str = Field(index=True)
    otp_hash: str
    purpose: OTPPurpose
    expires_at: datetime
    attempts: int = Field(default=0)
    consumed_at: Optional[datetime] = Field(default=None, sa_column=Column(DateTime(timezone=True), nullable=True))
    created_at: datetime = Field(sa_column=Column(DateTime(timezone=True), nullable=False, server_default=text("CURRENT_TIMESTAMP")))


class MagicLink(SQLModel, table=True):
    id: UUID = Field(default_factory=uuid4, primary_key=True)
    user_id: UUID = Field(foreign_key="users.id", index=True)
    purpose: MagicLinkPurpose
    token_hash: str = Field(index=True, unique=True)
    expires_at: datetime
    used_at: Optional[datetime] = Field(default=None, sa_column=Column(DateTime(timezone=True), nullable=True))
    revoked_at: Optional[datetime] = Field(default=None, sa_column=Column(DateTime(timezone=True), nullable=True))
    created_at: datetime = Field(sa_column=Column(DateTime(timezone=True), nullable=False, server_default=text("CURRENT_TIMESTAMP")))


class UserIdentity(SQLModel, table=True):
    __tablename__ = "useridentity"  # type: ignore
    id: UUID = Field(default_factory=uuid4, primary_key=True)
    user_id: UUID = Field(foreign_key="users.id", index=True)
    provider_name: str = Field(nullable=False)
    provider_user_id: str = Field(nullable=False)
    __table_args__ = (
        UniqueConstraint("provider_name", "provider_user_id"),
    )


class OAuthFlow(SQLModel, table=True):
    __tablename__ = "oauthflow"  # type: ignore
    id: UUID = Field(default_factory=uuid4, primary_key=True)
    state_hash: str = Field(index=True, unique=True)
    nonce: str
    code_verifier: str
    browser_bind_hash: str
    expires_at: datetime
    consumed_at: Optional[datetime] = Field(default=None, sa_column=Column(DateTime(timezone=True), nullable=True))
    created_at: datetime = Field(sa_column=Column(DateTime(timezone=True), nullable=False, server_default=text("CURRENT_TIMESTAMP")))

class Workspace(SQLModel,table=True):
    id : UUID = Field(
        sa_column=Column(
            PostgreSQLUUID(as_uuid=True),
            primary_key=True,
            server_default=text("gen_random_uuid()")
        )
    )

    tenant_id : UUID = Field(foreign_key="tenants.id")
    coordinator_id :UUID = Field(foreign_key="users.id")
    workspace_name: str =Field(nullable=False)
    description:str = Field(nullable=False)
    created_at: datetime = Field(sa_column=Column(DateTime(timezone=True), nullable=False, server_default=text("CURRENT_TIMESTAMP")))
    deleted_at: Optional[datetime] = Field(default=None, sa_column=Column(DateTime(timezone=True), nullable=True))

class WorkspaceMembers(SQLModel,table=True):
    __tablename__ = "workspace_members"

    id: UUID = Field(
        sa_column=Column(
            PostgreSQLUUID(as_uuid=True),
            primary_key=True,
            server_default=text("gen_random_uuid()")
        )
    )
    user_id :UUID = Field(foreign_key="users.id")
    workspace_id: UUID = Field(foreign_key="workspace.id")
    role :WorkspaceRole = Field(nullable=False)
    status: WorkspaceRoleStatus = Field(default=WorkspaceRoleStatus.ACTIVE)
    created_at: datetime = Field(sa_column=Column(DateTime(timezone=True), nullable=False, server_default=text("CURRENT_TIMESTAMP")))

class Link(SQLModel, table=True):
    __tablename__ = "links"  # type: ignore
    link_id: UUID = Field(
        sa_column=Column(
            PostgreSQLUUID(as_uuid=True),
            primary_key=True,
            server_default=text("gen_random_uuid()")
        )
    )
    workspace_id: UUID = Field(foreign_key="workspace.id", index=True)
    destination_url: str
    short_code: str = Field(index=True, unique=True, min_length=7, max_length=7)
    max_clicks_per_min: int = Field(default=5000, ge=1)
    creator_id: UUID = Field(foreign_key="users.id", index=True)
    created_at: datetime = Field(sa_column=Column(DateTime(timezone=True), nullable=False, server_default=text("CURRENT_TIMESTAMP")))
    trashed_at: Optional[datetime] = Field(default=None, sa_column=Column(DateTime(timezone=True), nullable=True))
    erase_scheduled_at: Optional[datetime] = Field(default=None, sa_column=Column(DateTime(timezone=True), nullable=True))
    expiry_timestamp: Optional[datetime] = Field(default=None, sa_column=Column(DateTime(timezone=True), nullable=True))
    qr_url: str


class LinkShare(SQLModel, table=True):
    __tablename__ = "link_share"  # type: ignore
    id: UUID = Field(default_factory=uuid4, primary_key=True)
    link_id: UUID = Field(foreign_key="links.link_id", index=True)
    user_id: UUID = Field(foreign_key="users.id", index=True)
    shared_by: UUID = Field(foreign_key="users.id")
    expires_at: datetime
    revoked_at: Optional[datetime] = Field(default=None, sa_column=Column(DateTime(timezone=True), nullable=True))
    created_at: datetime = Field(sa_column=Column(DateTime(timezone=True), nullable=False, server_default=text("CURRENT_TIMESTAMP")))


class Click(SQLModel, table=True):
    __tablename__ = "clicks"  # type: ignore
    id: UUID = Field(default_factory=uuid4, primary_key=True)
    link_id: UUID = Field(foreign_key="links.link_id", index=True)
    clicked_at: datetime = Field(sa_column=Column(DateTime(timezone=True), nullable=False, server_default=text("CURRENT_TIMESTAMP")))
    referrer: Optional[str] = Field(default=None)
    device: Optional[str] = Field(default=None)
    ip_hash: Optional[str] = Field(default=None, index=True)


class Report(SQLModel, table=True):
    __tablename__ = "reports"  # type: ignore
    id: UUID = Field(default_factory=uuid4, primary_key=True)
    tenant_id: UUID = Field(foreign_key="tenants.id", index=True)
    workspace_id: UUID = Field(foreign_key="workspace.id", index=True)
    requested_by: UUID = Field(foreign_key="users.id", index=True)
    format: str
    start_at: datetime
    end_at: datetime
    email_notification: bool = Field(default=False)
    status: str = Field(default="queued", index=True)
    progress: int = Field(default=0)
    object_key: Optional[str] = Field(default=None)
    error_message: Optional[str] = Field(default=None)
    created_at: datetime = Field(sa_column=Column(DateTime(timezone=True), nullable=False, server_default=text("CURRENT_TIMESTAMP")))
    started_at: Optional[datetime] = Field(default=None, sa_column=Column(DateTime(timezone=True), nullable=True))
    completed_at: Optional[datetime] = Field(default=None, sa_column=Column(DateTime(timezone=True), nullable=True))
    expires_at: Optional[datetime] = Field(default=None, sa_column=Column(DateTime(timezone=True), nullable=True))


class NotificationPreference(SQLModel, table=True):
    __tablename__ = "notification_prefs"  # type: ignore
    id: UUID = Field(default_factory=uuid4, primary_key=True)
    user_id: UUID = Field(foreign_key="users.id", index=True)
    event_type: str = Field(nullable=False)
    in_app: bool = Field(default=True)
    email: bool = Field(default=False)
    __table_args__ = (UniqueConstraint("user_id", "event_type"),)


class Notification(SQLModel, table=True):
    __tablename__ = "notifications"  # type: ignore
    id: UUID = Field(default_factory=uuid4, primary_key=True)
    user_id: UUID = Field(foreign_key="users.id", index=True)
    source_event_id: UUID
    event_type: str = Field(index=True)
    title: str
    body: str
    event_data: dict = Field(default_factory=dict, sa_column=Column(JSONB, nullable=False, server_default=text("'{}'::jsonb")))
    created_at: datetime = Field(sa_column=Column(DateTime(timezone=True), nullable=False, server_default=text("CURRENT_TIMESTAMP")))
    read_at: Optional[datetime] = Field(default=None, sa_column=Column(DateTime(timezone=True), nullable=True))
    __table_args__ = (UniqueConstraint("user_id", "source_event_id"),)
