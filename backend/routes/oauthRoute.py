import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlmodel import Session, select
from pydantic import BaseModel, EmailStr

from auth import gen_access_jwt_token, SECRET_KEY, ALGORITHM
import jwt
from db import get_session
from models import OAuthFlow, Tenants, User, UserIdentity, UserRole, Status
from oauth import config
from oauth.oidc import discovery, exchange_code, make_pkce_pair, validate_id_token
from schema import SignUpResponse, GoogleTenantSignup


router = APIRouter(prefix="/oauth", tags=["OAuth"])
BIND_COOKIE = "oauth_browser_bind"


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


@router.get("/google")
def google_login(
    session: Session = Depends(get_session),
):
    state = secrets.token_urlsafe(32)
    nonce = secrets.token_urlsafe(32)
    binding = secrets.token_urlsafe(32)
    verifier, challenge = make_pkce_pair()
    flow = OAuthFlow(
        state_hash=digest(state), nonce=nonce, code_verifier=verifier,
        browser_bind_hash=digest(binding),
        expires_at=datetime.now(timezone.utc) + timedelta(seconds=config.TRANSACTION_TTL),
    )
    session.add(flow)
    session.commit()

    authorization_endpoint = discovery()["authorization_endpoint"]
    params = {
        "response_type": "code", "client_id": config.CLIENT_ID,
        "redirect_uri": config.REDIRECT_URI, "scope": "openid email profile",
        "state": state, "nonce": nonce, "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    response = RedirectResponse(f"{authorization_endpoint}?{urlencode(params)}", status_code=302)
    response.set_cookie(
        BIND_COOKIE, binding, max_age=config.TRANSACTION_TTL, httponly=True,
        secure=False, samesite="lax", path="/oauth/google/callback",
    )
    return response


@router.get("/google/callback")
def google_callback(
    request: Request,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
    session: Session = Depends(get_session),
):
    if error:
        raise HTTPException(400, "Google sign-in was cancelled or denied.")
    binding = request.cookies.get(BIND_COOKIE)
    print(binding,state,code)
    if not code or not state: #or not binding
        raise HTTPException(400, "OAuth callback is missing required parameters.")

    flow = session.exec(
        select(OAuthFlow).where(OAuthFlow.state_hash == digest(state)).with_for_update()
    ).first()
    now = datetime.now(timezone.utc)
    if not flow or flow.consumed_at or flow.expires_at <= now:
        raise HTTPException(400, "OAuth sign-in expired or was already used.")
    # if not secrets.compare_digest(flow.browser_bind_hash, digest(binding)):
    #     raise HTTPException(400, "OAuth browser binding validation failed.")
    flow.consumed_at = now
    session.add(flow)
    session.commit()

    token_response = exchange_code(code, flow.code_verifier)
    claims = validate_id_token(token_response.get("id_token", ""), flow.nonce)
    provider_id = claims["sub"]
    email = claims["email"].strip().lower()
    name = claims.get("name") or email.split("@", 1)[0]

    identity = session.exec(
        select(UserIdentity).where(
            UserIdentity.provider_name == "google",
            UserIdentity.provider_user_id == provider_id,
        )
    ).first()
    if identity:
        user = session.get(User, identity.user_id)
        if not user or user.status != Status.ACTIVE:
            raise HTTPException(403, "This account is unavailable.")
    else:
        matching_user = session.exec(select(User).where(User.email == email)).first()
        if matching_user:
            if matching_user.status != Status.ACTIVE:
                raise HTTPException(403, "This account is unavailable.")
            user = matching_user
            session.add(UserIdentity(user_id=user.id, provider_name="google", provider_user_id=provider_id))
            session.commit()
            session.refresh(user)
        else:
            handoff = jwt.encode(
                {"sub": provider_id, "email": email, "name": name, "purpose": "google_tenant_signup",
                 "exp": now + timedelta(minutes=10)}, SECRET_KEY, algorithm=ALGORITHM
            )
            return RedirectResponse(
                f"{config.FRONTEND_URL}/signup?{urlencode({'email': email, 'name': name, 'google_handoff': handoff})}",
                status_code=303,
            )

    access_token = gen_access_jwt_token(SignUpResponse.model_validate(user),session)
    response = RedirectResponse(
        f"{config.FRONTEND_URL}/oauth/callback#{urlencode({'token': access_token})}",
        status_code=303,
    )
    response.delete_cookie(BIND_COOKIE, path="/oauth/google/callback")
    return response


@router.post("/google/signup")
def complete_google_signup(data: GoogleTenantSignup, session: Session = Depends(get_session)):
    try:
        claims = jwt.decode(data.handoff_token, SECRET_KEY, algorithms=[ALGORITHM])
    except jwt.InvalidTokenError as exc:
        raise HTTPException(400, "Google signup session is invalid or expired.") from exc
    if claims.get("purpose") != "google_tenant_signup":
        raise HTTPException(400, "Google signup session is invalid.")
    email = claims["email"].lower()
    provider_id = claims["sub"]
    domain = data.domain_name.lower().strip()
    if email.rsplit("@", 1)[-1] != domain[1:]:
        raise HTTPException(400, "Google email domain must match the company domain.")
    # if session.exec(select(User).where(User.email == email)).first():
    #     raise HTTPException(409, "Email already has an account.")
    if session.exec(select(Tenants).where(Tenants.domain == domain)).first():
        raise HTTPException(409, "Company domain is already registered.")
    tenant = Tenants(workspace_name=data.company_name, domain=domain)
    session.add(tenant)
    session.flush()
    user = User(tenant_id=tenant.id, email=email, name=claims["name"], role=UserRole.ADMIN, hash_pwd=None, status=Status.ACTIVE)
    session.add(user)
    session.flush()
    session.add(UserIdentity(user_id=user.id, provider_name="google", provider_user_id=provider_id))
    session.commit()
    session.refresh(user)
    print(user)
    return {"token": gen_access_jwt_token(SignUpResponse.model_validate(user),session)}
