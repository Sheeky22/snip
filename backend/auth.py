import os

from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pwdlib import PasswordHash
import jwt
from datetime import datetime, timezone, timedelta
from uuid import UUID
from dotenv import load_dotenv
from fastapi import HTTPException, Depends, Response
from sqlmodel import select, Session

from db import get_session
from models import Status, User, UserSessions
from schema import SignUpResponse, JWTPayload, UserRole
from rate_limit import check_user_limit

SESSION_EXPIRIY_TIME_DAY=7

load_dotenv()

password_hash = PasswordHash.recommended()

def hash_pwd(pwd:str):
    return password_hash.hash(pwd)

def pwd_verification(pwd,hashed_pwd):
    return password_hash.verify(pwd,hashed_pwd)

SECRET_KEY = os.environ["SECRET_KEY"]
ALGORITHM = "HS256"
LOGIN_EXPIRY_TIME=60


def gen_access_jwt_token(user:SignUpResponse,session):

    print(user)
    session_exist = session.exec(select(UserSessions).where(UserSessions.user_id == user.id)).first()
    now = datetime.now(timezone.utc)
    if session_exist:
        session_exist.revoked_at = now
        session.add(session_exist)
        session.flush()
    expired_at = now + timedelta(SESSION_EXPIRIY_TIME_DAY)
    user_session = UserSessions(user_id=user.id, expires_at=expired_at, last_refreshed=now)
    session.add(user_session)
    session.commit()
    session.refresh(user_session)
    payload = {
        "id": str(user.id),
        "sid":str(user_session.sid),
        "role": user.role,
        "tenant_id":str(user.tenant_id),
        "token_type":"access",
        "iat": datetime.now(timezone.utc),
        "exp": datetime.now(timezone.utc) + timedelta(minutes=LOGIN_EXPIRY_TIME)
    }

    token = jwt.encode(
        payload,
        SECRET_KEY,
        algorithm=ALGORITHM
    )

    return token

def verify_jwt_token(token: str):
    try:
        payload = jwt.decode(
            token,
            SECRET_KEY,
            algorithms=[ALGORITHM]
        )

        return payload


    except jwt.InvalidTokenError:
        raise HTTPException(
            status_code=401,
            detail="Invalid or expired token",
            headers={"WWW-Authenticate": "Bearer"}
        )

security = HTTPBearer()
async def get_current_user(
    response: Response,
    credentials: HTTPAuthorizationCredentials = Depends(security),
    session: Session = Depends(get_session),
):
    token = credentials.credentials

    payload = verify_jwt_token(token)
    if payload.get("token_type") != "access":
        raise HTTPException(
            status_code=403,
            detail="Access token required"
        )

    current_user = JWTPayload.model_validate(payload)
    try:
        session_id = UUID(payload["sid"])
        db_session = session.exec(select(UserSessions).where(UserSessions.sid == session_id)).first()
        user = session.get(User, current_user.id)
    except Exception as exc:
        raise HTTPException(status_code=401, detail="Invalid access session.") from exc
    now = datetime.now(timezone.utc)
    if (
        not db_session
        or db_session.revoked_at is not None
        or db_session.expires_at <= now
        or not user
        or user.status != Status.ACTIVE
        or str(user.tenant_id) != current_user.tenant_id
    ):
        raise HTTPException(status_code=401, detail="Access session is no longer active.")
    # Roles can change while a JWT is still valid, so authorize with the
    # current database role instead of a stale token claim.
    current_user.role = UserRole(user.role.value)
    await check_user_limit(current_user.id, response)
    return current_user
