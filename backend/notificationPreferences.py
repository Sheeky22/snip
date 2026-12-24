from uuid import UUID

from sqlmodel import Session, select

from models import NotificationPreference

PREFERENCE_DEFAULTS = {
    "report.ready": (True, True, False),
    "link.shared": (True, True, False),
    "share.expiring": (True, False, False),
    "link.spike": (True, True, False),
    "link.updated": (True, False, False),
    "link.deleted": (True, False, False),
    "user.disabled": (True, False, False),
    "security.email": (False, True, True),
}


def ensure_preferences(session: Session, user_id: UUID) -> list[NotificationPreference]:
    rows = session.exec(select(NotificationPreference).where(NotificationPreference.user_id == user_id)).all()
    by_type = {row.event_type: row for row in rows}
    changed = False
    for event_type, (in_app, email, _) in PREFERENCE_DEFAULTS.items():
        if event_type not in by_type:
            by_type[event_type] = NotificationPreference(
                user_id=user_id,
                event_type=event_type,
                in_app=in_app,
                email=email,
            )
            session.add(by_type[event_type])
            changed = True
    if changed:
        session.commit()
    return list(by_type.values())


def email_enabled(session: Session, user_id: UUID, event_type: str) -> bool:
    row = session.exec(select(NotificationPreference).where(
        NotificationPreference.user_id == user_id,
        NotificationPreference.event_type == event_type,
    )).first()
    defaults = PREFERENCE_DEFAULTS.get(event_type, (True, False, False))
    return row.email if row else defaults[1]


def in_app_enabled(session: Session, user_id: UUID, event_type: str) -> bool:
    row = session.exec(select(NotificationPreference).where(
        NotificationPreference.user_id == user_id,
        NotificationPreference.event_type == event_type,
    )).first()
    defaults = PREFERENCE_DEFAULTS.get(event_type, (True, False, False))
    return row.in_app if row else defaults[0]
