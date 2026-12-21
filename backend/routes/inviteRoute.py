from datetime import datetime, timezone, timedelta
from uuid import UUID

from fastapi import Depends, APIRouter, HTTPException
from sqlmodel import Session, select

from auth import hash_pwd, gen_access_jwt_token, get_current_user
from db import get_session
from magicLinkService import (
    INVITE_EXPIRIES_HOURS,
    INVITE_LINK_MINUTES,
    RESET_LINK_MINUTES,
    get_valid_magic_link,
    issue_magic_link,
    revoke_magic_links,
)
from models import MagicLinkPurpose, User, Tenants
from rbac import require_permission
from schema import (
    Invite,
    InviteAgain,
    InviteRevoke,
    InviteResend,
    JWTPayload,
    MagicLinkAccept,
    MagicLinkToken,
    SignUpResponse,
    Status,
    UserRole,
)

router = APIRouter(prefix="/invite", tags=["invite"])


def admin_for_tenant(payload: JWTPayload, target: User):
    # if payload.role != UserRole.ADMIN:
    #     raise HTTPException(status_code=403, detail="Admin access required.")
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


@router.post("/")
async def invite_user(
    invite: Invite,
    session: Session = Depends(get_session),
    payload: JWTPayload = Depends(require_permission("invite:send")),
):
    # if payload.role != UserRole.ADMIN:
    #     raise HTTPException(status_code=403, detail="Admin access required.")
    valid_expiry(invite.invite_expiry_time)
    if invite.role == UserRole.ADMIN:
        raise HTTPException(status_code=422, detail="Invites cannot assign the admin role.")
    tenant = session.get(Tenants, UUID(payload.tenant_id))
    if not tenant:
        raise HTTPException(status_code=404, detail="Company not found.")
    check_company_email(invite.email, tenant)
    existing = session.exec(select(User).where(User.email == invite.email)).first()
    if existing:
        raise HTTPException(status_code=409, detail="Email is already registered.")

    new_user = User(
        tenant_id=tenant.id,
        email=invite.email,
        name=invite.name,
        role=invite.role,
        hash_pwd="!invite-pending!",
        status=Status.INVITED,
        invite_expiry_time=datetime.now(timezone.utc) + timedelta(hours=invite.invite_expiry_time),
    )
    session.add(new_user)
    session.commit()
    session.refresh(new_user)
    await issue_magic_link(
        session, new_user, MagicLinkPurpose.INVITE,
        INVITE_LINK_MINUTES[invite.invite_expiry_time], invite.note,
    )
    return {"message": "Invitation email sent.", "user": new_user}


@router.post("/resend")
async def invite_resend(
    request: InviteResend,
    session: Session = Depends(get_session),
    payload: JWTPayload = Depends(get_current_user),
):
    user = session.get(User, UUID(request.id))
    if not user:
        raise HTTPException(status_code=404, detail="User not found.")
    admin_for_tenant(payload, user)
    if user.status != Status.INVITED:
        raise HTTPException(status_code=409, detail="Only pending invitations can be resent.")
    if not user.invite_expiry_time or user.invite_expiry_time <= datetime.now(timezone.utc):
        raise HTTPException(status_code=409, detail="This invitation has expired; start a fresh invitation.")
    expiry_minutes = max(1, int((user.invite_expiry_time - datetime.now(timezone.utc)).total_seconds() // 60))
    await issue_magic_link(session, user, MagicLinkPurpose.INVITE, expiry_minutes, is_resend=True)
    return {"message": "Invitation email resent.", "user": user}


@router.post("/again")
async def invite_again(
    request: InviteAgain,
    session: Session = Depends(get_session),
    payload: JWTPayload = Depends(require_permission("invite:send")),
):
    valid_expiry(request.invite_expiry_time)
    user = session.get(User, UUID(request.user_id))
    if not user:
        raise HTTPException(status_code=404, detail="User not found.")
    admin_for_tenant(payload, user)
    if user.status != Status.INVITE_REVOKED and not (
        user.status == Status.INVITED and user.invite_expiry_time and user.invite_expiry_time <= datetime.now(timezone.utc)
    ):
        raise HTTPException(status_code=409, detail="Only revoked or expired invitations can be started again.")
    tenant = session.get(Tenants, user.tenant_id)
    check_company_email(user.email, tenant)
    user.status = Status.INVITED
    user.invite_expiry_time = datetime.now(timezone.utc) + timedelta(hours=request.invite_expiry_time)
    session.add(user)
    session.commit()
    await issue_magic_link(
        session, user, MagicLinkPurpose.INVITE,
        INVITE_LINK_MINUTES[request.invite_expiry_time], request.note,
    )
    return {"message": "New invitation email sent.", "user": user}


@router.post("/revoke")
def invite_revoke(
    request: InviteRevoke,
    session: Session = Depends(get_session),
    payload: JWTPayload = Depends(require_permission("invite:send")),
):
    user = session.get(User, UUID(request.id))
    if not user:
        raise HTTPException(status_code=404, detail="User not found.")
    admin_for_tenant(payload, user)
    if user.status != Status.INVITED:
        raise HTTPException(status_code=409, detail="Only pending invitations can be revoked.")
    revoke_magic_links(session, user.id, MagicLinkPurpose.INVITE)
    user.status = Status.INVITE_REVOKED
    user.invite_expiry_time = None
    session.add(user)
    session.commit()
    return {"message": "Invitation revoked.", "user": user}


@router.post("/accept/validate")
def validate_invite(request: MagicLinkToken, session: Session = Depends(get_session)):
    link = get_valid_magic_link(session, request.token, MagicLinkPurpose.INVITE)
    user = session.get(User, link.user_id)
    if user.status != Status.INVITED:
        raise HTTPException(status_code=400, detail="This invitation is no longer active.")
    return {"valid": True, "verified_email": user.email, "name": user.name}


@router.post("/accept")
def accept_invite(request: MagicLinkAccept, session: Session = Depends(get_session)):
    link = get_valid_magic_link(session, request.token, MagicLinkPurpose.INVITE)
    user = session.get(User, link.user_id)
    if user.status != Status.INVITED:
        raise HTTPException(status_code=400, detail="This invitation is no longer active.")
    user.hash_pwd = hash_pwd(request.new_password)
    user.status = Status.ACTIVE
    user.invite_expiry_time = None
    link.used_at = datetime.now(timezone.utc)
    session.add(user)
    session.add(link)
    session.commit()
    session.refresh(user)
    token = gen_access_jwt_token(SignUpResponse.model_validate(user),session)
    return {"message": "Account activated.", "token_hash": token}


@router.post("/members/{user_id}/password-reset-link")
async def send_password_reset_link(
    user_id: UUID,
    session: Session = Depends(get_session),
    payload: JWTPayload = Depends(get_current_user),
):
    user = session.get(User, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found.")
    admin_for_tenant(payload, user)
    if user.role == UserRole.ADMIN or user.status == Status.DISABLE:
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


# @router.get("/members")
# def list_members(
#     session: Session = Depends(get_session),
#     payload: JWTPayload = Depends(require_permission("members:read")),
# ):
#     members = session.exec(select(User).where(User.tenant_id == UUID(payload.tenant_id))).all()
#     now = datetime.now(timezone.utc)
#     return [
#         {
#             "id": member.id,
#             "name": member.name,
#             "email": member.email,
#             "role": member.role,
#             "status": "invite_expired" if member.status == Status.INVITED and member.invite_expiry_time and member.invite_expiry_time <= now else member.status.value,
#         }
#         for member in members
#     ]
#
#
# @router.post("/members/{user_id}/disable")
# def disable_member(
#     user_id: UUID,
#     session: Session = Depends(get_session),
#     payload: JWTPayload = Depends(require_permission("member:update")),
# ):
#     user = session.get(User, user_id)
#     if not user:
#         raise HTTPException(status_code=404, detail="User not found.")
#     admin_for_tenant(payload, user)
#     if str(user.id) == payload.id:
#         raise HTTPException(status_code=409, detail="This account cannot be disabled here.")
#     revoke_magic_links(session, user.id, MagicLinkPurpose.INVITE)
#     revoke_magic_links(session, user.id, MagicLinkPurpose.ADMIN_PASSWORD_RESET)
#     user.status = Status.DISABLE
#     user.invite_expiry_time = None
#     session.add(user)
#     session.commit()
#     return {"message": "Member disabled.", "user": user}
#
#
# @router.post("/members/{user_id}/enable")
# def enable_member(
#     user_id: UUID,
#     session: Session = Depends(get_session),
#     payload: JWTPayload = Depends(require_permission("member:update")),
# ):
#     user = session.get(User, user_id)
#     if not user:
#         raise HTTPException(status_code=404, detail="User not found.")
#     admin_for_tenant(payload, user)
#     if user.status != Status.DISABLE:
#         raise HTTPException(status_code=409, detail="Only disabled members can be enabled.")
#     user.status = Status.ACTIVE
#     session.add(user)
#     session.commit()
#     return {"message": "Member enabled.", "user": user}
