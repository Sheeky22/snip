from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlmodel import Session, func, select

from auth import get_current_user
from db import get_session
from models import Notification, NotificationPreference
from notificationPreferences import PREFERENCE_DEFAULTS, ensure_preferences
from rbac import require_permission
from schema import JWTPayload, NotificationPreferenceUpdate

router = APIRouter(tags=["notifications"])


@router.get("/notifications")
def list_notifications(session: Session = Depends(get_session), payload: JWTPayload = Depends(require_permission("notifications:read"))):
    rows = session.exec(
        select(Notification)
        .where(Notification.user_id == UUID(payload.id))
        .order_by(Notification.created_at.desc())
        .limit(100)
    ).all()
    return [{
        "id": str(row.id),
        "event_type": row.event_type,
        "title": row.title,
        "body": row.body,
        "metadata": row.event_data,
        "created_at": row.created_at,
        "read_at": row.read_at,
    } for row in rows]


@router.get("/notifications/unread-count")
def unread_count(session: Session = Depends(get_session), payload: JWTPayload = Depends(require_permission("notifications:read"))):
    count = session.exec(select(func.count(Notification.id)).where(
        Notification.user_id == UUID(payload.id), Notification.read_at == None,
    )).one()
    return {"unread_count": count}


@router.post("/notifications/read-all")
def mark_all_read(session: Session = Depends(get_session), payload: JWTPayload = Depends(require_permission("notifications:read"))):
    rows = session.exec(select(Notification).where(
        Notification.user_id == UUID(payload.id), Notification.read_at == None,
    )).all()
    now = datetime.now(timezone.utc)
    for row in rows:
        row.read_at = now
        session.add(row)
    session.commit()
    return {"updated": len(rows)}


@router.post("/notifications/{notification_id}/read")
def mark_read(notification_id: UUID, session: Session = Depends(get_session), payload: JWTPayload = Depends(require_permission("notifications:read"))):
    row = session.exec(select(Notification).where(
        Notification.id == notification_id,
        Notification.user_id == UUID(payload.id),
    )).first()
    if not row:
        raise HTTPException(404, "Notification not found.")
    if row.read_at is None:
        row.read_at = datetime.now(timezone.utc)
        session.add(row)
        session.commit()
    return {"id": str(row.id), "read_at": row.read_at}


@router.get("/notification-preferences")
def get_preferences(session: Session = Depends(get_session), payload: JWTPayload = Depends(require_permission("notifications:preferences:update"))):
    rows = ensure_preferences(session, UUID(payload.id))
    return [{
        "event_type": row.event_type,
        "in_app": row.in_app,
        "email": row.email,
        "always_on": PREFERENCE_DEFAULTS[row.event_type][2],
    } for row in rows]


@router.put("/notification-preferences")
def update_preferences(req: NotificationPreferenceUpdate, session: Session = Depends(get_session), payload: JWTPayload = Depends(require_permission("notifications:preferences:update"))):
    defaults = PREFERENCE_DEFAULTS.get(req.event_type)
    if defaults is None:
        raise HTTPException(404, "Notification event type not found.")
    if defaults[2]:
        raise HTTPException(409, "Security email preferences are always on.")
    ensure_preferences(session, UUID(payload.id))
    row = session.exec(select(NotificationPreference).where(
        NotificationPreference.user_id == UUID(payload.id),
        NotificationPreference.event_type == req.event_type,
    )).first()
    row.in_app = req.in_app
    row.email = req.email
    session.add(row)
    session.commit()
    return {"event_type": row.event_type, "in_app": row.in_app, "email": row.email, "always_on": False}
