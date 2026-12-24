
from fastapi import Depends, APIRouter, HTTPException, Request, Response
from sqlmodel import Session, select
from datetime import datetime, timezone
from uuid import UUID

from auth import (
    hash_pwd,
    pwd_verification,
    gen_access_jwt_token,
)
from db import get_session
from models import User, Tenants, OTPChallenge, OTPPurpose
from otpService import OTP_MAX_ATTEMPTS, request_otp, validate_otp
from schema import (
    TenantSignup,
    TenantSignupVerify,
    UserRole,
    SignUpResponse,
    UserLogin,
    Status,
    OTPPasswordReset,
    OtpRequest,
    LoginOTPResend,
    LoginOTPVerify,
)
from rate_limit import check_auth_limits

router = APIRouter(prefix="/auth", tags=["Auth"])


@router.post("/signup/otp/request")
async def signup_otp_request(signup: TenantSignup, request: Request, response: Response, session: Session = Depends(get_session)):
    await check_auth_limits(request, signup.email, response)
    existing_user = session.exec(select(User).where(User.email == signup.email)).first()
    existing_tenant = session.exec(select(Tenants).where(Tenants.domain == signup.domain_name)).first()
    if not existing_user and not existing_tenant:
        await request_otp(session, signup.email, OTPPurpose.SIGNUP)
    return {"message": "If the details are available, a verification code has been sent."}


@router.post("/signup/otp/resend")
async def signup_otp_resend(otp_request: OtpRequest, request: Request, response: Response, session: Session = Depends(get_session)):
    await check_auth_limits(request, otp_request.email, response)
    existing_user = session.exec(select(User).where(User.email == otp_request.email)).first()
    if not existing_user:
        await request_otp(session, otp_request.email, OTPPurpose.SIGNUP)
    return {"message": "If the details are available, a verification code has been sent."}


@router.post("/signup", response_model=SignUpResponse)
def create_workspace(signup: TenantSignupVerify, session: Session = Depends(get_session)):
    validate_otp(session, signup.email, signup.otp, OTPPurpose.SIGNUP)
    if session.exec(select(User).where(User.email == signup.email)).first():
        raise HTTPException(status_code=409, detail="Email Already Registered!")
    if session.exec(select(Tenants).where(Tenants.domain == signup.domain_name)).first():
        raise HTTPException(status_code=409, detail="Domain Already Registered!")

    company = Tenants(workspace_name=signup.company_name, domain=signup.domain_name)
    session.add(company)
    session.flush()
    user = User(
        tenant_id=company.id,
        email=signup.email,
        name=signup.name,
        role=UserRole.ADMIN,
        hash_pwd=hash_pwd(signup.pwd),
    )
    session.add(user)
    session.commit()
    session.refresh(user)
    return user


@router.post("/login")
async def login_user(login_details: UserLogin, request: Request, response: Response, session: Session = Depends(get_session)):
    await check_auth_limits(request, login_details.email, response)
    user = session.exec(select(User).where(User.email == login_details.email)).first()
    if user:
        if user.status == Status.INVITED:
            raise HTTPException(status_code=401, detail="Accept the invitation link to set a password.")
        if user.status == Status.DISABLE:
            raise HTTPException(status_code=403, detail="This account is disabled. Contact your administrator.")
        if user.hash_pwd and pwd_verification(login_details.pwd, user.hash_pwd):
            challenge = await request_otp(
                session,
                user.email,
                OTPPurpose.LOGIN,
                user_id=user.id,
            )
            return {
                "message": "A verification code has been sent to your email.",
                "otp_required": True,
                "challenge_id": str(challenge.id),
            }
        raise HTTPException(status_code=401, detail="Invalid Credentials!")
    raise HTTPException(status_code=404, detail="User Not Found!")


def _get_pending_login_challenge(
    session: Session,
    challenge_id: UUID,
) -> tuple[OTPChallenge, User]:
    challenge = session.get(OTPChallenge, challenge_id)
    now = datetime.now(timezone.utc)
    if (
        not challenge
        or challenge.purpose != OTPPurpose.LOGIN
        or challenge.user_id is None
        or challenge.consumed_at is not None
        or challenge.expires_at <= now
        or challenge.attempts >= OTP_MAX_ATTEMPTS
    ):
        raise HTTPException(400, "Login verification expired. Sign in again.")

    user = session.get(User, challenge.user_id)
    if not user or user.status != Status.ACTIVE or user.email.lower() != challenge.email.lower():
        raise HTTPException(401, "This account is unavailable.")
    return challenge, user


@router.post("/login/otp/resend")
async def login_otp_resend(
    login_otp: LoginOTPResend,
    request: Request,
    response: Response,
    session: Session = Depends(get_session),
):
    _, user = _get_pending_login_challenge(session, login_otp.challenge_id)
    await check_auth_limits(request, user.email, response)
    new_challenge = await request_otp(
        session,
        user.email,
        OTPPurpose.LOGIN,
        user_id=user.id,
    )
    return {
        "message": "A verification code has been sent to your email.",
        "otp_required": True,
        "challenge_id": str(new_challenge.id),
    }


@router.post("/login/otp/verify")
def login_otp_verify(login_otp: LoginOTPVerify, session: Session = Depends(get_session)):
    challenge, user = _get_pending_login_challenge(session, login_otp.challenge_id)
    validate_otp(
        session,
        challenge.email,
        login_otp.otp,
        OTPPurpose.LOGIN,
        challenge_id=challenge.id,
    )
    user = session.get(User, challenge.user_id)
    if not user or user.status != Status.ACTIVE:
        raise HTTPException(status_code=401, detail="Invalid credentials.")
    token = gen_access_jwt_token(SignUpResponse.model_validate(user), session)
    return {"message": "Logged In Successfully!", "token_hash": token}


@router.post("/password-reset/otp/request")
async def password_reset_otp_request(otp_request: OtpRequest, request: Request, response: Response, session: Session = Depends(get_session)):
    await check_auth_limits(request, otp_request.email, response)
    user = session.exec(select(User).where(User.email == otp_request.email)).first()
    if user and user.status == Status.ACTIVE:
        await request_otp(session, otp_request.email, OTPPurpose.PASSWORD_RESET)
    return {"message": "If that email has an account, we’ve sent a code."}


@router.post("/password-reset/otp/complete")
def password_reset_otp_complete(request: OTPPasswordReset, session: Session = Depends(get_session)):
    validate_otp(session, request.email, request.otp, OTPPurpose.PASSWORD_RESET)
    user = session.exec(select(User).where(User.email == request.email)).first()
    if not user or user.status != Status.ACTIVE:
        raise HTTPException(status_code=400, detail="Invalid or expired OTP. Request a new code.")
    user.hash_pwd = hash_pwd(request.new_password)
    session.add(user)
    session.commit()
    return {"message": "Password updated successfully."}
