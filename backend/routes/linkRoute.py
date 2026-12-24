import hashlib
import hmac
import os
import secrets
import string
from datetime import datetime, timedelta, timezone
from io import BytesIO
from uuid import UUID, uuid4, uuid5, NAMESPACE_URL

import qrcode
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import RedirectResponse
from sqlmodel import Session, func, select
from urllib.parse import urlsplit

from auth import get_current_user
from db import get_session
from models import Click, Link, LinkShare, Status, User, UserRole, Workspace, WorkspaceMembers, WorkspaceRole, WorkspaceRoleStatus
from oauth import config
from schema import JWTPayload, LinkCreate, LinkUpdate, LinkShareCreate
from linkStorage import presign_qr, upload_qr
from linkCache import cache_link, get_cached_link
from rate_limit import claim_link_spike_alert, check_link_click_limit, check_redirect_ip_limit, release_link_spike_alert
from queueing.events import ClickEvent, NotificationEvent, ShareExpiringEvent, TrashEraseEvent
from queueing.rabbitmq import publish_click, publish_notification, publish_share_expiring, publish_trash
from rbac import authorize_workspace

router = APIRouter(tags=["links"])
BASE62 = string.ascii_letters + string.digits


def _validate_url(value: str) -> str:
    parsed = urlsplit(value.strip())
    if parsed.scheme not in {"http", "https"} or not parsed.netloc or not parsed.hostname:
        raise HTTPException(422, "Destination URL must start with http:// or https:// and include a host.")
    return value.strip()


def _active(link: Link):
    now = datetime.now(timezone.utc)
    if link.trashed_at or (link.expiry_timestamp and link.expiry_timestamp <= now):
        raise HTTPException(410, "This link is in the trash or expired.")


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
        "max_clicks_per_min": link.max_clicks_per_min,
        "short_url": short_url, "creator_id": str(link.creator_id),
        "created_at": link.created_at, "trashed_at": link.trashed_at,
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
async def create_link(req: LinkCreate, session: Session = Depends(get_session), payload: JWTPayload = Depends(get_current_user)):
    access = authorize_workspace(session, req.workspace_id, payload, "link:create")
    workspace, role = access.workspace, access.membership.role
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
        max_clicks_per_min=req.max_clicks_per_min,
        creator_id=UUID(payload.id), expiry_timestamp=req.expires_at,
        qr_url=object_key,
    )
    session.add(link)
    session.commit()
    session.refresh(link)
    await cache_link(link)
    return _serialize(link, role, payload.id) | {"short_url": short_url}


@router.get("/links/workspace/{workspace_id}")
def list_workspace_links(workspace_id: UUID, session: Session = Depends(get_session), payload: JWTPayload = Depends(get_current_user)):
    role = authorize_workspace(session, workspace_id, payload, "link:read").membership.role
    links = session.exec(select(Link).where(
        Link.workspace_id == workspace_id, Link.trashed_at == None
    ).order_by(Link.created_at.desc())).all()
    counts = _click_counts(session, [link.link_id for link in links])
    return [_serialize(link, role, payload.id) | {"click_count": counts.get(link.link_id, 0)} for link in links]


@router.patch("/links/{link_id}")
async def update_link(link_id: UUID, req: LinkUpdate, session: Session = Depends(get_session), payload: JWTPayload = Depends(get_current_user)):
    link = session.get(Link, link_id)
    if not link:
        raise HTTPException(404, "Link not found.")
    _active(link)
    role = authorize_workspace(session, link.workspace_id, payload, "link:manage", link.creator_id).membership.role
    link.destination_url = _validate_url(req.destination_url)
    session.add(link)
    session.commit()
    session.refresh(link)
    await cache_link(link)
    if link.creator_id != UUID(payload.id):
        actor = session.get(User, UUID(payload.id))
        short_url = f"{config.BASE_URL.rstrip('/')}/r/{link.short_code}"
        await publish_notification(NotificationEvent(
            event_id=uuid4(),
            event_type="link.updated",
            recipient_ids=[link.creator_id],
            title="Link changed",
            body=f"{actor.name if actor else 'A teammate'} changed the destination of {short_url}.",
            metadata={"link_id": str(link.link_id), "workspace_id": str(link.workspace_id), "short_url": short_url},
        ))
    return _serialize(link, role, payload.id)


@router.get("/links/{link_id}/qr-url")
def get_qr_url(link_id: UUID, download: bool = False, session: Session = Depends(get_session), payload: JWTPayload = Depends(get_current_user)):
    if payload.role == UserRole.ADMIN:
        raise HTTPException(403, "Company admins do not have workspace link access.")
    link = session.get(Link, link_id)
    if not link:
        raise HTTPException(404, "Link not found.")
    _active(link)
    try:
        role = authorize_workspace(session, link.workspace_id, payload, "link:read").membership.role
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
    authorize_workspace(session, link.workspace_id, payload, "link:share", link.creator_id)
    users = session.exec(select(User).where(User.tenant_id == UUID(payload.tenant_id), User.status == Status.ACTIVE)).all()
    workspace_users = set(session.exec(select(WorkspaceMembers.user_id).where(
        WorkspaceMembers.workspace_id == link.workspace_id, WorkspaceMembers.status == WorkspaceRoleStatus.ACTIVE
    )).all())
    return [{"id": str(user.id), "name": user.name, "email": user.email} for user in users if user.id not in workspace_users]


@router.post("/links/{link_id}/shares")
async def share_link(link_id: UUID, req: LinkShareCreate, session: Session = Depends(get_session), payload: JWTPayload = Depends(get_current_user)):
    link = session.get(Link, link_id)
    if not link:
        raise HTTPException(404, "Link not found.")
    _active(link)
    authorize_workspace(session, link.workspace_id, payload, "link:share", link.creator_id)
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
    actor = session.get(User, UUID(payload.id))
    short_url = f"{config.BASE_URL.rstrip('/')}/r/{link.short_code}"
    for share in rows:
        event_id = uuid5(NAMESPACE_URL, f"link.shared:{share.id}:{share.expires_at.isoformat()}")
        await publish_notification(NotificationEvent(
            event_id=event_id,
            event_type="link.shared",
            recipient_ids=[share.user_id],
            title="Link shared with you",
            body=f"{actor.name if actor else 'A teammate'} shared {short_url} with you until {share.expires_at:%b %d, %Y %H:%M UTC}.",
            metadata={"link_id": str(link.link_id), "workspace_id": str(link.workspace_id), "short_url": short_url, "expires_at": share.expires_at.isoformat()},
            email_subject="A Snip link was shared with you",
            email_body=f"{actor.name if actor else 'A teammate'} shared this link with you: {short_url}\nYour view access ends {share.expires_at:%b %d, %Y %H:%M UTC}.",
        ))
        expiry_event_id = uuid5(NAMESPACE_URL, f"share.expiring:{share.id}:{share.expires_at.isoformat()}")
        expiry_event = NotificationEvent(
            event_id=expiry_event_id,
            event_type="share.expiring",
            recipient_ids=list({share.user_id, share.shared_by}),
            title="Shared access ending soon",
            body=f"View access to {short_url} ends in about a day.",
            metadata={"share_id": str(share.id), "link_id": str(link.link_id), "short_url": short_url, "expires_at": share.expires_at.isoformat()},
        )
        await publish_share_expiring(ShareExpiringEvent(
            notification=expiry_event,
            share_id=share.id,
            expected_expires_at=share.expires_at,
        ))
    return {"message": "Read-only access granted.", "shared_count": len(rows)}


@router.get("/links/shared-with-me")
def shared_with_me(session: Session = Depends(get_session), payload: JWTPayload = Depends(get_current_user)):
    if payload.role == UserRole.ADMIN:
        raise HTTPException(403, "Company admins do not have workspace link access.")
    now = datetime.now(timezone.utc)
    shares = session.exec(select(LinkShare).where(
        LinkShare.user_id == UUID(payload.id), LinkShare.revoked_at == None, LinkShare.expires_at > now
    )).all()
    results = []
    counts = _click_counts(session, list({share.link_id for share in shares}))
    for share in shares:
        link = session.get(Link, share.link_id)
        if not link or link.trashed_at or (link.expiry_timestamp and link.expiry_timestamp <= now):
            continue
        results.append({"link_id": str(link.link_id), "destination_url": link.destination_url,
                        "short_url": f"{config.BASE_URL.rstrip('/')}/r/{link.short_code}",
                        "max_clicks_per_min": link.max_clicks_per_min,
                        "expires_at": share.expires_at, "workspace_id": str(link.workspace_id),
                        "click_count": counts.get(link.link_id, 0)})
    return results


@router.get("/links/trash")
def list_trashed_links(session: Session = Depends(get_session), payload: JWTPayload = Depends(get_current_user)):
    if payload.role == UserRole.ADMIN:
        raise HTTPException(403, "Company admins do not have workspace link access.")
    user_id = UUID(payload.id)
    rows = session.exec(
        select(Link, Workspace, WorkspaceMembers.role)
        .join(Workspace, Link.workspace_id == Workspace.id)
        .join(WorkspaceMembers, WorkspaceMembers.workspace_id == Workspace.id)
        .where(
            WorkspaceMembers.user_id == user_id,
            WorkspaceMembers.status == WorkspaceRoleStatus.ACTIVE,
            Workspace.deleted_at == None,
            Link.trashed_at != None,
        )
        .order_by(Link.trashed_at.desc())
    ).all()
    links = [
        (link, workspace, role)
        for link, workspace, role in rows
        if role == WorkspaceRole.COORDINATOR or link.creator_id == user_id
    ]
    counts = _click_counts(session, [link.link_id for link, _, _ in links])
    return [
        _serialize(link, role, payload.id)
        | {
            "click_count": counts.get(link.link_id, 0),
            "workspace_name": workspace.workspace_name,
            "erase_at": link.trashed_at + timedelta(days=30),
        }
        for link, workspace, role in links
    ]


@router.post("/links/{link_id}/trash")
async def trash_link(link_id: UUID, session: Session = Depends(get_session), payload: JWTPayload = Depends(get_current_user)):
    link = session.exec(select(Link).where(Link.link_id == link_id).with_for_update()).first()
    if not link:
        raise HTTPException(404, "Link not found.")
    role = authorize_workspace(session, link.workspace_id, payload, "link:manage", link.creator_id).membership.role
    if link.trashed_at:
        raise HTTPException(409, "Link is already in the trash.")
    trashed_at = datetime.now(timezone.utc)
    link.trashed_at = trashed_at
    session.add(link)
    session.flush()
    queued = await publish_trash(TrashEraseEvent(link_id=link.link_id, trashed_at=trashed_at))
    if not queued:
        session.rollback()
        raise HTTPException(503, "Could not schedule permanent deletion. The link was not moved to the trash.")
    link.erase_scheduled_at = datetime.now(timezone.utc)
    session.add(link)
    session.commit()
    await cache_link(link)
    print(f"[queue] link moved to trash link={link.link_id} erase_after_days=30", flush=True)
    if link.creator_id != UUID(payload.id):
        actor = session.get(User, UUID(payload.id))
        short_url = f"{config.BASE_URL.rstrip('/')}/r/{link.short_code}"
        await publish_notification(NotificationEvent(
            event_id=uuid4(),
            event_type="link.deleted",
            recipient_ids=[link.creator_id],
            title="Link moved to Trash",
            body=f"{actor.name if actor else 'A teammate'} moved {short_url} to Trash.",
            metadata={"link_id": str(link.link_id), "workspace_id": str(link.workspace_id), "short_url": short_url},
        ))
    return {"message": "Link moved to trash. It will be permanently deleted in 30 days."}


@router.post("/links/{link_id}/restore")
async def restore_link(link_id: UUID, session: Session = Depends(get_session), payload: JWTPayload = Depends(get_current_user)):
    link = session.exec(select(Link).where(Link.link_id == link_id).with_for_update()).first()
    if not link:
        raise HTTPException(404, "Link not found.")
    role = authorize_workspace(session, link.workspace_id, payload, "link:restore", link.creator_id).membership.role
    if not link.trashed_at:
        raise HTTPException(409, "Link is not in the trash.")
    link.trashed_at = None
    link.erase_scheduled_at = None
    session.add(link)
    session.commit()
    await cache_link(link)
    print(f"[queue] link restored; delayed erase will be skipped link={link.link_id}", flush=True)
    return {"message": "Link restored."}


@router.get("/r/{short_code}")
async def resolve_short_link(short_code: str, request: Request, response: Response, session: Session = Depends(get_session)):
    await check_redirect_ip_limit(request, response)
    cached_link = await get_cached_link(short_code)
    if cached_link is None:
        link = session.exec(select(Link).where(Link.short_code == short_code)).first()
        if not link:
            raise HTTPException(404, "Short link not found.")
        _active(link)
        await cache_link(link)
        cached_link = {
            "link_id": str(link.link_id),
            "short_code": link.short_code,
            "destination_url": link.destination_url,
            "creator_id": str(link.creator_id),
            "workspace_id": str(link.workspace_id),
            "max_clicks_per_min": link.max_clicks_per_min,
            "expiry_timestamp": link.expiry_timestamp.isoformat() if link.expiry_timestamp else None,
            "trashed_at": link.trashed_at.isoformat() if link.trashed_at else None,
        }
    if cached_link["trashed_at"]:
        raise HTTPException(410, "This link is in the trash or expired.")
    expiry_timestamp = cached_link["expiry_timestamp"]
    if expiry_timestamp and datetime.fromisoformat(expiry_timestamp) <= datetime.now(timezone.utc):
        raise HTTPException(410, "This link is in the trash or expired.")

    link_id = UUID(cached_link["link_id"])
    creator_id = UUID(cached_link["creator_id"])
    workspace_id = UUID(cached_link["workspace_id"])
    max_clicks_per_min = int(cached_link["max_clicks_per_min"])
    try:
        await check_link_click_limit(short_code, max_clicks_per_min, response)
    except HTTPException as exc:
        if exc.status_code == 429 and await claim_link_spike_alert(short_code):
            coordinators = session.exec(select(WorkspaceMembers.user_id).where(
                WorkspaceMembers.workspace_id == workspace_id,
                WorkspaceMembers.role == WorkspaceRole.COORDINATOR,
                WorkspaceMembers.status == WorkspaceRoleStatus.ACTIVE,
            )).all()
            recipients = list(set([creator_id, *coordinators]))
            short_url = f"{config.BASE_URL.rstrip('/')}/r/{short_code}"
            published = await publish_notification(NotificationEvent(
                event_id=uuid4(),
                event_type="link.spike",
                recipient_ids=recipients,
                title="Traffic limit reached",
                body=f"{short_url} reached its configured limit of {max_clicks_per_min} clicks per minute.",
                metadata={"link_id": str(link_id), "workspace_id": str(workspace_id), "short_url": short_url, "max_clicks_per_min": max_clicks_per_min},
                email_subject="A Snip link reached its traffic limit",
                email_body=f"{short_url} reached its configured limit of {max_clicks_per_min} clicks per minute.",
            ))
            if not published:
                await release_link_spike_alert(short_code)
        raise
    destination = cached_link["destination_url"]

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
        event = ClickEvent(
            click_id=uuid4(),
            link_id=link_id,
            clicked_at=datetime.now(timezone.utc),
            referrer=request.headers.get("referer", "")[:2048] or None,
            device=device,
            ip_hash=ip_hash,
        )
        await publish_click(event)
    else:
        print(f"[queue] skipped bot click for link={link_id}", flush=True)

    return RedirectResponse(destination, status_code=302)


