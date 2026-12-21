import hashlib
import hmac
import logging
import os
import secrets
import string
from datetime import datetime, timezone
from io import BytesIO
from uuid import UUID, uuid4

import qrcode
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlmodel import Session, func, select
from urllib.parse import urlsplit

from auth import get_current_user
from db import get_session
from models import Click, Link, LinkShare, Status, User, UserRole, Workspace, WorkspaceMembers, WorkspaceRole, WorkspaceRoleStatus
from oauth import config
from schema import JWTPayload, LinkCreate, LinkUpdate, LinkShareCreate
from linkStorage import presign_qr, upload_qr

router = APIRouter(tags=["links"])
BASE62 = string.ascii_letters + string.digits
logger = logging.getLogger(__name__)


def _validate_url(value: str) -> str:
    parsed = urlsplit(value.strip())
    if parsed.scheme not in {"http", "https"} or not parsed.netloc or not parsed.hostname:
        raise HTTPException(422, "Destination URL must start with http:// or https:// and include a host.")
    return value.strip()


def _get_workspace_role(session: Session, workspace_id: UUID, payload: JWTPayload):
    workspace = session.get(Workspace, workspace_id)
    if not workspace or workspace.deleted_at or str(workspace.tenant_id) != payload.tenant_id:
        raise HTTPException(404, "Workspace not found.")
    membership = session.exec(select(WorkspaceMembers).where(
        WorkspaceMembers.workspace_id == workspace_id,
        WorkspaceMembers.user_id == UUID(payload.id),
        WorkspaceMembers.status == WorkspaceRoleStatus.ACTIVE,
    )).first()
    if not membership:
        raise HTTPException(403, "You are not an active member of this workspace.")
    return workspace, membership.role


def _active(link: Link):
    now = datetime.now(timezone.utc)
    if link.revoked_at or (link.expiry_timestamp and link.expiry_timestamp <= now):
        raise HTTPException(410, "This link is revoked or expired.")


def _new_code(session: Session) -> str:
    for _ in range(10):
        code = "".join(secrets.choice(BASE62) for _ in range(7))
        if not session.exec(select(Link.link_id).where(Link.short_code == code)).first():
            return code
    raise HTTPException(503, "Could not allocate a short code. Try again.")


def _serialize(link: Link, workspace_role: WorkspaceRole, caller_id: str):
    base = config.BASE_URL.rstrip("/")
    short_url = f"{base}/r/{link.short_code}"
    return {
        "link_id": str(link.link_id), "workspace_id": str(link.workspace_id),
        "destination_url": link.destination_url, "short_code": link.short_code,
        "short_url": short_url, "creator_id": str(link.creator_id),
        "created_at": link.created_at, "revoked_at": link.revoked_at,
        "expiry_timestamp": link.expiry_timestamp,
        "qr_url": link.qr_url,
        "can_manage": workspace_role == WorkspaceRole.COORDINATOR or str(link.creator_id) == caller_id,
    }


def _click_counts(session: Session, link_ids: list[UUID]) -> dict[UUID, int]:
    if not link_ids:
        return {}
    rows = session.exec(
        select(Click.link_id, func.count(Click.id))
        .where(Click.link_id.in_(link_ids))
        .group_by(Click.link_id)
    ).all()
    return {link_id: count for link_id, count in rows}


@router.post("/links")
def create_link(req: LinkCreate, session: Session = Depends(get_session), payload: JWTPayload = Depends(get_current_user)):
    workspace, role = _get_workspace_role(session, req.workspace_id, payload)
    if role not in {WorkspaceRole.MEMBER, WorkspaceRole.COORDINATOR}:
        raise HTTPException(403, "Viewers cannot create links.")
    destination = _validate_url(req.destination_url)
    now = datetime.now(timezone.utc)
    if req.expires_at and req.expires_at <= now:
        raise HTTPException(422, "Expiry must be in the future.")
    code = _new_code(session)
    link_id = uuid4()
    short_url = f"{config.BASE_URL.rstrip('/')}/r/{code}"
    qr_bytes = BytesIO()
    qrcode.make(short_url).save(qr_bytes, format="PNG")
    object_key = f"qr-codes/{link_id}.png"
    upload_qr(object_key, qr_bytes.getvalue())
    link = Link(
        link_id=link_id, workspace_id=workspace.id, destination_url=destination, short_code=code,
        creator_id=UUID(payload.id), expiry_timestamp=req.expires_at,
        qr_url=object_key,
    )
    session.add(link)
    session.commit()
    session.refresh(link)
    return _serialize(link, role, payload.id) | {"short_url": short_url}


@router.get("/links/workspace/{workspace_id}")
def list_workspace_links(workspace_id: UUID, session: Session = Depends(get_session), payload: JWTPayload = Depends(get_current_user)):
    _, role = _get_workspace_role(session, workspace_id, payload)
    links = session.exec(select(Link).where(Link.workspace_id == workspace_id).order_by(Link.created_at.desc())).all()
    counts = _click_counts(session, [link.link_id for link in links])
    return [_serialize(link, role, payload.id) | {"click_count": counts.get(link.link_id, 0)} for link in links]


@router.patch("/links/{link_id}")
def update_link(link_id: UUID, req: LinkUpdate, session: Session = Depends(get_session), payload: JWTPayload = Depends(get_current_user)):
    link = session.get(Link, link_id)
    if not link:
        raise HTTPException(404, "Link not found.")
    _active(link)
    _, role = _get_workspace_role(session, link.workspace_id, payload)
    if role != WorkspaceRole.COORDINATOR and str(link.creator_id) != payload.id:
        raise HTTPException(403, "Members can edit only links they created.")
    link.destination_url = _validate_url(req.destination_url)
    session.add(link)
    session.commit()
    session.refresh(link)
    return _serialize(link, role, payload.id)


@router.get("/links/{link_id}/qr-url")
def get_qr_url(link_id: UUID, download: bool = False, session: Session = Depends(get_session), payload: JWTPayload = Depends(get_current_user)):
    link = session.get(Link, link_id)
    if not link:
        raise HTTPException(404, "Link not found.")
    _active(link)
    try:
        _, role = _get_workspace_role(session, link.workspace_id, payload)
        allowed = True
    except HTTPException as exc:
        if exc.status_code not in {403, 404}:
            raise
        role = None
        allowed = False
    if not allowed:
        now = datetime.now(timezone.utc)
        share = session.exec(select(LinkShare).where(
            LinkShare.link_id == link.link_id,
            LinkShare.user_id == UUID(payload.id),
            LinkShare.revoked_at == None,
            LinkShare.expires_at > now,
        )).first()
        if not share:
            raise HTTPException(403, "You do not have access to this QR code.")
    return {"url": presign_qr(link.qr_url, download), "expires_in": 300}


@router.get("/links/{link_id}/share-candidates")
def share_candidates(link_id: UUID, session: Session = Depends(get_session), payload: JWTPayload = Depends(get_current_user)):
    link = session.get(Link, link_id)
    if not link:
        raise HTTPException(404, "Link not found.")
    _, role = _get_workspace_role(session, link.workspace_id, payload)
    if role != WorkspaceRole.COORDINATOR and str(link.creator_id) != payload.id:
        raise HTTPException(403, "Only the creator or workspace coordinator can share this link.")
    users = session.exec(select(User).where(User.tenant_id == UUID(payload.tenant_id), User.status == Status.ACTIVE)).all()
    workspace_users = set(session.exec(select(WorkspaceMembers.user_id).where(
        WorkspaceMembers.workspace_id == link.workspace_id, WorkspaceMembers.status == WorkspaceRoleStatus.ACTIVE
    )).all())
    return [{"id": str(user.id), "name": user.name, "email": user.email} for user in users if user.id not in workspace_users]


@router.post("/links/{link_id}/shares")
def share_link(link_id: UUID, req: LinkShareCreate, session: Session = Depends(get_session), payload: JWTPayload = Depends(get_current_user)):
    link = session.get(Link, link_id)
    if not link:
        raise HTTPException(404, "Link not found.")
    _active(link)
    _, role = _get_workspace_role(session, link.workspace_id, payload)
    if role != WorkspaceRole.COORDINATOR and str(link.creator_id) != payload.id:
        raise HTTPException(403, "Only the creator or workspace coordinator can share this link.")
    now = datetime.now(timezone.utc)
    if req.expires_at <= now or (link.expiry_timestamp and req.expires_at > link.expiry_timestamp):
        raise HTTPException(422, "Share expiry must be in the future and no later than the link expiry.")
    workspace_users = set(session.exec(select(WorkspaceMembers.user_id).where(
        WorkspaceMembers.workspace_id == link.workspace_id, WorkspaceMembers.status == WorkspaceRoleStatus.ACTIVE
    )).all())
    rows = []
    for user_id in set(req.user_ids):
        user = session.get(User, user_id)
        if not user or user.tenant_id != UUID(payload.tenant_id) or user.status != Status.ACTIVE:
            raise HTTPException(404, "A tenant member was not found.")
        if user_id in workspace_users:
            raise HTTPException(422, "Links can only be shared with people outside this workspace.")
        existing = session.exec(select(LinkShare).where(LinkShare.link_id == link.link_id, LinkShare.user_id == user_id)).first()
        if existing:
            existing.shared_by = UUID(payload.id)
            existing.expires_at = req.expires_at
            existing.revoked_at = None
            rows.append(existing)
        else:
            rows.append(LinkShare(link_id=link.link_id, user_id=user_id, shared_by=UUID(payload.id), expires_at=req.expires_at))
    session.add_all(rows)
    session.commit()
    return {"message": "Read-only access granted.", "shared_count": len(rows)}


@router.get("/links/shared-with-me")
def shared_with_me(session: Session = Depends(get_session), payload: JWTPayload = Depends(get_current_user)):
    now = datetime.now(timezone.utc)
    shares = session.exec(select(LinkShare).where(
        LinkShare.user_id == UUID(payload.id), LinkShare.revoked_at == None, LinkShare.expires_at > now
    )).all()
    results = []
    counts = _click_counts(session, list({share.link_id for share in shares}))
    for share in shares:
        link = session.get(Link, share.link_id)
        if not link or link.revoked_at or (link.expiry_timestamp and link.expiry_timestamp <= now):
            continue
        results.append({"link_id": str(link.link_id), "destination_url": link.destination_url,
                        "short_url": f"{config.BASE_URL.rstrip('/')}/r/{link.short_code}",
                        "expires_at": share.expires_at, "workspace_id": str(link.workspace_id),
                        "click_count": counts.get(link.link_id, 0)})
    return results


@router.delete("/links/{link_id}")
def delete_link(link_id: UUID, session: Session = Depends(get_session), payload: JWTPayload = Depends(get_current_user)):
    link = session.get(Link, link_id)
    if not link:
        raise HTTPException(404, "Link not found.")
    _active(link)
    _, role = _get_workspace_role(session, link.workspace_id, payload)
    if role != WorkspaceRole.COORDINATOR and str(link.creator_id) != payload.id:
        raise HTTPException(403, "Members can revoke only links they created.")
    link.revoked_at = datetime.now(timezone.utc)
    session.add(link)
    session.commit()
    return {"message": "Link revoked."}


@router.get("/r/{short_code}")
def resolve_short_link(short_code: str, request: Request, session: Session = Depends(get_session)):
    link = session.exec(select(Link).where(Link.short_code == short_code)).first()
    if not link:
        raise HTTPException(404, "Short link not found.")
    _active(link)
    destination = link.destination_url

    client_ip = request.client.host if request.client else None
    ip_hash = None
    if client_ip:
        pepper = os.environ.get("CLICK_IP_HASH_SECRET") or os.environ.get("SECRET_KEY")
        if pepper:
            ip_hash = hmac.new(pepper.encode(), client_ip.encode(), hashlib.sha256).hexdigest()

    user_agent = request.headers.get("user-agent", "").lower()
    if not user_agent:
        device = "unknown"
    elif any(token in user_agent for token in ("bot", "crawler", "spider", "preview")):
        device = "bot"
    elif "ipad" in user_agent or "tablet" in user_agent:
        device = "tablet"
    elif any(token in user_agent for token in ("mobile", "iphone", "android")):
        device = "mobile"
    else:
        device = "desktop"

    if device != "bot":
        try:
            session.add(Click(
                link_id=link.link_id,
                referrer=request.headers.get("referer", "")[:2048] or None,
                device=device,
                ip_hash=ip_hash,
            ))
            session.commit()
        except Exception:
            session.rollback()
            logger.exception("Failed to record click for short code %s", short_code)

    return RedirectResponse(destination, status_code=302)


