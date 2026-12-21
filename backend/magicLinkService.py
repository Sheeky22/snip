import hashlib
import os
import secrets
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode
from uuid import UUID

from fastapi import HTTPException
from sqlmodel import Session, select

from emailService import send_magic_link_email
from models import MagicLink, MagicLinkPurpose, Status, User

INVITE_EXPIRIES_HOURS = {24, 48, 168}
INVITE_LINK_MINUTES = {hours: hours * 60 for hours in INVITE_EXPIRIES_HOURS}
RESET_LINK_MINUTES = 30
MAX_DAILY_RESENDS = 5


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


async def issue_magic_link(
    session: Session,
    user: User,
    purpose: MagicLinkPurpose,
    expiry_minutes: int,
    note: str | None = None,
    is_resend: bool = False,
) -> MagicLink:
    now = datetime.now(timezone.utc)
    if is_resend:
        sent_today = session.exec(
            select(MagicLink).where(
                MagicLink.user_id == user.id,
                MagicLink.purpose == purpose,
                MagicLink.created_at >= now - timedelta(days=1),
            )
        ).all()
        if len(sent_today) >= MAX_DAILY_RESENDS + 1:
            raise HTTPException(status_code=429, detail="Daily resend limit reached.")

    previous = session.exec(
        select(MagicLink).where(
            MagicLink.user_id == user.id,
            MagicLink.purpose == purpose,
            MagicLink.used_at == None,
            MagicLink.revoked_at == None,
        )
    ).all()
    for link in previous:
        link.revoked_at = now
        session.add(link)

    raw_token = secrets.token_urlsafe(32)
    magic_link = MagicLink(
        user_id=user.id,
        purpose=purpose,
        token_hash=_token_hash(raw_token),
        expires_at=now + timedelta(minutes=expiry_minutes),
    )
    session.add(magic_link)
    session.commit()
    session.refresh(magic_link)

    base_url = os.environ.get("FRONTEND_URL", "http://localhost:3000").rstrip("/")
    path = "invite/accept" if purpose == MagicLinkPurpose.INVITE else "password-reset/link"
    await send_magic_link_email(
        user.email,
        f"{base_url}/{path}?{urlencode({'token': raw_token})}",
        purpose.value,
        expiry_minutes,
        note,
    )
    return magic_link


def get_valid_magic_link(session: Session, token: str, purpose: MagicLinkPurpose) -> MagicLink:
    link = session.exec(
        select(MagicLink)
        .where(MagicLink.token_hash == _token_hash(token), MagicLink.purpose == purpose)
        .with_for_update()
    ).first()
    now = datetime.now(timezone.utc)
    if not link or link.used_at or link.revoked_at or link.expires_at <= now:
        raise HTTPException(status_code=400, detail="This link is expired, revoked, or already used. Ask an admin to resend it.")
    user = session.get(User, link.user_id)
    if not user or user.status == Status.DISABLE:
        raise HTTPException(status_code=400, detail="This account is disabled. Contact your administrator.")
    return link


def revoke_magic_links(session: Session, user_id: UUID, purpose: MagicLinkPurpose) -> None:
    now = datetime.now(timezone.utc)
    links = session.exec(
        select(MagicLink).where(
            MagicLink.user_id == user_id,
            MagicLink.purpose == purpose,
            MagicLink.used_at == None,
            MagicLink.revoked_at == None,
        )
    ).all()
    for link in links:
        link.revoked_at = now
        session.add(link)
