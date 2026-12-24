import hashlib
import hmac
import os
import secrets
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

from fastapi import HTTPException
from sqlmodel import Session, select

from emailService import send_otp_email
from models import OTPChallenge, OTPPurpose

OTP_LIFETIME_MINUTES = 10
OTP_MAX_ATTEMPTS = 5
OTP_PEPPER = os.environ.get("OTP_PEPPER", os.environ["SECRET_KEY"])


def _hash_otp(code: str, challenge_id: UUID, email: str, purpose: OTPPurpose) -> str:
    message = f"{challenge_id}:{email.lower()}:{purpose.value}:{code}"
    return hmac.new(OTP_PEPPER.encode(), message.encode(), hashlib.sha256).hexdigest()


def verify_otp(code: str, challenge: OTPChallenge) -> bool:
    return hmac.compare_digest(
        _hash_otp(code, challenge.id, challenge.email, challenge.purpose),
        challenge.otp_hash,
    )


async def request_otp(
    session: Session,
    email: str,
    purpose: OTPPurpose,
    user_id: UUID | None = None,
) -> OTPChallenge:
    now = datetime.now(timezone.utc)
    pending = session.exec(
        select(OTPChallenge).where(
            OTPChallenge.email == email,
            OTPChallenge.purpose == purpose,
            OTPChallenge.consumed_at == None,
        )
    ).all()
    for previous in pending:
        previous.consumed_at = now
        session.add(previous)

    challenge_id = uuid4()
    code = f"{secrets.randbelow(1_000_000):06d}"
    challenge = OTPChallenge(
        user_id=user_id,
        id=challenge_id,
        email=email,
        otp_hash=_hash_otp(code, challenge_id, email, purpose),
        purpose=purpose,
        expires_at=now + timedelta(minutes=OTP_LIFETIME_MINUTES),
    )
    session.add(challenge)
    session.commit()
    session.refresh(challenge)
    await send_otp_email(email, code, OTP_LIFETIME_MINUTES, purpose.value)
    return challenge


def validate_otp(
    session: Session,
    email: str,
    code: str,
    purpose: OTPPurpose,
    challenge_id: UUID | None = None,
) -> OTPChallenge:
    query = select(OTPChallenge).where(
        OTPChallenge.email == email,
        OTPChallenge.purpose == purpose,
        OTPChallenge.consumed_at == None,
    )
    if challenge_id is not None:
        query = query.where(OTPChallenge.id == challenge_id)
    challenge = session.exec(
        query.order_by(OTPChallenge.created_at.desc()).with_for_update()
    ).first()
    now = datetime.now(timezone.utc)
    if not challenge or challenge.expires_at <= now or challenge.attempts >= OTP_MAX_ATTEMPTS:
        raise HTTPException(status_code=400, detail="Invalid or expired OTP. Request a new code.")

    challenge.attempts += 1
    if not verify_otp(code, challenge):
        if challenge.attempts >= OTP_MAX_ATTEMPTS:
            challenge.consumed_at = now
        session.add(challenge)
        session.commit()
        raise HTTPException(status_code=400, detail="Invalid or expired OTP. Request a new code.")

    challenge.consumed_at = now
    session.add(challenge)
    session.commit()
    session.refresh(challenge)
    return challenge
