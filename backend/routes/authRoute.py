
from fastapi import Depends, APIRouter, HTTPException
from sqlmodel import Session, select

from auth import (
    hash_pwd,
    pwd_verification,
    gen_access_jwt_token,
    get_current_user,
)
from db import get_session
from models import User, Tenants, OTPPurpose, UserSessions
from otpService import request_otp, validate_otp
from schema import (
    TenantSignup,
    TenantSignupVerify,
    UserRole,
    SignUpResponse,
    UserLogin,
    Status,
    OTPPasswordReset,
    OtpRequest,
    OTPVerify,
)

router = APIRouter(prefix="/auth", tags=["Auth"])


@router.post("/signup/otp/request")
async def signup_otp_request(signup: TenantSignup, session: Session = Depends(get_session)):
    existing_user = session.exec(select(User).where(User.email == signup.email)).first()
    existing_tenant = session.exec(select(Tenants).where(Tenants.domain == signup.domain_name)).first()
    if not existing_user and not existing_tenant:
        await request_otp(session, signup.email, OTPPurpose.SIGNUP)
    return {"message": "If the details are available, a verification code has been sent."}


@router.post("/signup/otp/resend")
async def signup_otp_resend(request: OtpRequest, session: Session = Depends(get_session)):
    existing_user = session.exec(select(User).where(User.email == request.email)).first()
    if not existing_user:
        await request_otp(session, request.email, OTPPurpose.SIGNUP)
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
def login_user(login_details: UserLogin, session: Session = Depends(get_session)):
    user = session.exec(select(User).where(User.email == login_details.email)).first()
    if user:
        if user.status == Status.INVITED:
            raise HTTPException(status_code=401, detail="Accept the invitation link to set a password.")
        if user.status == Status.DISABLE:
            raise HTTPException(status_code=403, detail="This account is disabled. Contact your administrator.")
        if user.hash_pwd and pwd_verification(login_details.pwd, user.hash_pwd):
            token = gen_access_jwt_token(SignUpResponse.model_validate(user),session)
            return {"message": "Logged In Successfully!", "token_hash": token}
        raise HTTPException(status_code=401, detail="Invalid Credentials!")
    raise HTTPException(status_code=404, detail="User Not Found!")


@router.post("/otp/request")
async def otp_request(request: OtpRequest, session: Session = Depends(get_session)):
    user = session.exec(select(User).where(User.email == request.email)).first()
    if user and user.status == Status.ACTIVE:
        await request_otp(session, request.email, OTPPurpose.LOGIN)
    return {"message": "If that email has an account, we’ve sent a code."}


@router.post("/otp/resend")
async def otp_resend(request: OtpRequest, session: Session = Depends(get_session)):
    user = session.exec(select(User).where(User.email == request.email)).first()
    if user and user.status == Status.ACTIVE:
        await request_otp(session, request.email, OTPPurpose.LOGIN)
    return {"message": "If that email has an account, we’ve sent a code."}


@router.post("/otp/verify")
def otp_verify(request: OTPVerify, session: Session = Depends(get_session)):
    validate_otp(session, request.email, request.otp, OTPPurpose.LOGIN)
    user = session.exec(select(User).where(User.email == request.email)).first()
    if not user or user.status != Status.ACTIVE:
        raise HTTPException(status_code=401, detail="Invalid credentials.")
    token = gen_access_jwt_token(SignUpResponse.model_validate(user), session)
    return {"message": "Logged In Successfully!", "token_hash": token}


@router.post("/password-reset/otp/request")
async def password_reset_otp_request(request: OtpRequest, session: Session = Depends(get_session)):
    user = session.exec(select(User).where(User.email == request.email)).first()
    if user and user.status == Status.ACTIVE:
        await request_otp(session, request.email, OTPPurpose.PASSWORD_RESET)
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
