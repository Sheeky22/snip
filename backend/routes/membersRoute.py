from datetime import datetime, timezone, timedelta
from uuid import UUID, uuid4

from fastapi import Depends, APIRouter, HTTPException
from sqlmodel import Session, select

from auth import hash_pwd, get_current_user
from db import get_session
from magicLinkService import (
    INVITE_EXPIRIES_HOURS,
    INVITE_LINK_MINUTES,
    RESET_LINK_MINUTES,
    get_valid_magic_link,
    issue_magic_link,
    revoke_magic_links,
)
from models import MagicLinkPurpose, User, Tenants, UserRole as ModelUserRole, UserSessions, Workspace, WorkspaceMembers, WorkspaceRole, WorkspaceRoleStatus
from queueing.events import NotificationEvent
from queueing.rabbitmq import publish_notification
from rbac import require_permission
from schema import (
    JWTPayload,
    MagicLinkAccept,
    MagicLinkToken,
    Status,
    UserRoleUpdate,
    UserRole,
)

router = APIRouter(prefix="/members", tags=["members"])


def admin_for_tenant(payload: JWTPayload, target: User):
    if payload.tenant_id != str(target.tenant_id):
        raise HTTPException(status_code=403, detail="Invalid tenant.")


def valid_expiry(hours: int):
    if hours not in INVITE_EXPIRIES_HOURS:
        raise HTTPException(status_code=422, detail="Invite expiry must be 24, 48, or 168 hours.")


def check_company_email(email: str, tenant: Tenants):
    domain = email.rsplit("@", 1)[-1].lower()
    print(domain)
    print(tenant.domain.lower())
    if domain != tenant.domain.lower()[1:]:
        raise HTTPException(status_code=422, detail="Invite email must use the company domain.")

@router.post("/{user_id}/password-reset-link")
async def send_password_reset_link(
    user_id: UUID,
    session: Session = Depends(get_session),
    payload: JWTPayload = Depends(require_permission("tenant:members:password-reset")),
):
    user = session.get(User, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found.")
    admin_for_tenant(payload, user)
    if user.status == Status.DISABLE:
        raise HTTPException(status_code=409, detail="Password reset link is unavailable for this account.")
    await issue_magic_link(session, user, MagicLinkPurpose.ADMIN_PASSWORD_RESET, RESET_LINK_MINUTES)
    return {"message": "Password reset email sent."}


@router.post("/password-reset-link/validate")
def validate_password_reset_link(request: MagicLinkToken, session: Session = Depends(get_session)):
    link = get_valid_magic_link(session, request.token, MagicLinkPurpose.ADMIN_PASSWORD_RESET)
    user = session.get(User, link.user_id)
    return {"valid": True, "verified_email": user.email}


@router.post("/password-reset-link/complete")
def complete_password_reset_link(request: MagicLinkAccept, session: Session = Depends(get_session)):
    link = get_valid_magic_link(session, request.token, MagicLinkPurpose.ADMIN_PASSWORD_RESET)
    user = session.get(User, link.user_id)
    user.hash_pwd = hash_pwd(request.new_password)
    link.used_at = datetime.now(timezone.utc)
    session.add(user)
    session.add(link)
    session.commit()
    return {"message": "Password updated successfully."}


@router.get("/")
def list_members(
    session: Session = Depends(get_session),
    payload: JWTPayload = Depends(require_permission("tenant:members:read")),
):
    members = session.exec(select(User).where(User.tenant_id == UUID(payload.tenant_id))).all()
    now = datetime.now(timezone.utc)
    return [
        {
            "id": member.id,
            "name": member.name,
            "email": member.email,
            "role": member.role,
            "status": "invite_expired" if member.status == Status.INVITED and member.invite_expiry_time and member.invite_expiry_time <= now else member.status.value,
        }
        for member in members
    ]


@router.post("/{user_id}/disable")
async def disable_member(
    user_id: UUID,
    session: Session = Depends(get_session),
    payload: JWTPayload = Depends(require_permission("tenant:members:disable")),
):
    user = session.get(User, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found.")
    admin_for_tenant(payload, user)
    if user.role == UserRole.ADMIN or str(user.id) == payload.id:
        raise HTTPException(status_code=409, detail="This account cannot be disabled here.")
    revoke_magic_links(session, user.id, MagicLinkPurpose.INVITE)
    revoke_magic_links(session, user.id, MagicLinkPurpose.ADMIN_PASSWORD_RESET)
    user.status = Status.DISABLE
    user.invite_expiry_time = None
    session.add(user)
    now = datetime.now(timezone.utc)
    sessions = session.exec(select(UserSessions).where(
        UserSessions.user_id == user.id,
        UserSessions.revoked_at == None,
    )).all()
    for user_session in sessions:
        user_session.revoked_at = now
        session.add(user_session)
    session.commit()
    affected_workspaces = session.exec(select(WorkspaceMembers.workspace_id).where(
        WorkspaceMembers.user_id == user.id,
        WorkspaceMembers.status == WorkspaceRoleStatus.ACTIVE,
    )).all()
    coordinators = session.exec(
        select(WorkspaceMembers.user_id)
        .join(Workspace, Workspace.id == WorkspaceMembers.workspace_id)
        .where(
            WorkspaceMembers.workspace_id.in_(affected_workspaces),
            Workspace.tenant_id == user.tenant_id,
            Workspace.deleted_at == None,
            WorkspaceMembers.role == WorkspaceRole.COORDINATOR,
            WorkspaceMembers.status == WorkspaceRoleStatus.ACTIVE,
            WorkspaceMembers.user_id != user.id,
        )
    ).all()
    if coordinators:
        await publish_notification(NotificationEvent(
            event_id=uuid4(),
            event_type="user.disabled",
            recipient_ids=list(set(coordinators)),
            title="Member disabled",
            body=f"{user.name} was disabled by a company admin.",
            metadata={"user_id": str(user.id), "tenant_id": str(user.tenant_id)},
        ))
    return {"message": "Member disabled.", "user": user}


@router.post("/{user_id}/enable")
def enable_member(
    user_id: UUID,
    session: Session = Depends(get_session),
    payload: JWTPayload = Depends(require_permission("tenant:members:enable")),
):
    user = session.get(User, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found.")
    admin_for_tenant(payload, user)
    if user.status != Status.DISABLE:
        raise HTTPException(status_code=409, detail="Only disabled members can be enabled.")
    user.status = Status.ACTIVE
    session.add(user)
    session.commit()
    return {"message": "Member enabled.", "user": user}


@router.patch("/{user_id}/role")
def update_member_role(
    user_id: UUID,
    request: UserRoleUpdate,
    session: Session = Depends(get_session),
    payload: JWTPayload = Depends(require_permission("tenant:members:role:update")),
):
    user = session.get(User, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found.")
    admin_for_tenant(payload, user)
    if user.id == UUID(payload.id):
        raise HTTPException(status_code=409, detail="You cannot change your own company role.")
    if user.status == Status.DISABLE:
        raise HTTPException(status_code=409, detail="Enable this member before changing their role.")
    user.role = ModelUserRole(request.role.value)
    session.add(user)
    now = datetime.now(timezone.utc)
    sessions = session.exec(select(UserSessions).where(
        UserSessions.user_id == user.id,
        UserSessions.revoked_at == None,
    )).all()
    for user_session in sessions:
        user_session.revoked_at = now
        session.add(user_session)
    session.commit()
    session.refresh(user)
    return {"message": "Company role updated.", "user": user}
