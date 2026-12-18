from fastapi import APIRouter, Depends, HTTPException, Request, status, BackgroundTasks, Response
from fastapi.responses import RedirectResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from app.api.v1.models.user import User
from app.api.v1.schemas.auth import (
    MagicLinkRequest, MagicLinkVerify, OTPRequest, OTPVerify, LoginResponse, 
    ResendVerificationRequest, ForgotPasswordRequest, ResetPasswordRequest,
)
from app.api.v1.services.auth import (create_magic_link, verify_magic_token, create_otp, 
    verify_otp,
)
from app.api.v1.services.user import login_user_by_id, verify_email, reset_password
from app.utils.emails import (
    send_magic_link, send_otp, send_safely, send_verification_email, send_password_reset_email,
)
from app.db.database import get_db
from app.core.rate_limiting import check_rate_limit
from app.core.security import (create_email_verification_token, create_password_reset_token, 
    set_auth_cookie,
)
from app.core.security_checks import (validate_email_format, validate_otp_format, 
    validate_token_format, validate_password_strength,
)
import logging
import os

auth_router = APIRouter()
FRONTEND_URL = os.getenv("FRONTEND_URL", "http://localhost:5173").rstrip("/")

def _enforce(action: str, *identifiers: str):
    for identifier in identifiers:
        allowed, reason = check_rate_limit(identifier, action)
        if not allowed:
            raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=reason)


async def _get_or_create_user(db: AsyncSession, email: str) -> User:
    result = await db.execute(select(User).where(User.email == email))
    user = result.scalar_one_or_none()
    if not user:
        user = User(email=email)
        db.add(user)
        await db.commit()
        await db.refresh(user)
    return user


# ── Magic link ─────────────────────────────────────────────────────────

@auth_router.post("/magic-link")
async def request_magic_link(
    payload: MagicLinkRequest, request: Request,
    background_tasks: BackgroundTasks, db: AsyncSession = Depends(get_db),
):
    _enforce("magic_link_request", request.client.host, payload.email)
    user = await _get_or_create_user(db, payload.email)
    token = await create_magic_link(db, user)
    background_tasks.add_task(send_safely, send_magic_link, user.email, token)
    return {"message": "Magic link sent"}

@auth_router.post("/magic-link/verify", response_model=LoginResponse)
async def verify_magic_link(
    payload: MagicLinkVerify, request: Request, response: Response,
    db: AsyncSession = Depends(get_db),
):
    validate_token_format(payload.token)
    _enforce("magic_link_verify", request.client.host)

    user_id = await verify_magic_token(db, payload.token)
    if not user_id:
        raise HTTPException(status_code=400, detail="Invalid or expired token.")

    result = await login_user_by_id(db, user_id)
    set_auth_cookie(response, result["access_token"])
    return result

# @auth_router.post("/magic-link")
# async def request_magic_link(payload: MagicLinkRequest, request: Request, db: AsyncSession = Depends(get_db)):
#     client_ip = request.client.host
#     validate_email_format(payload.email)

#     # check by IP and by email to catch both distributed and single-user abuse
#     for identifier in [client_ip, payload.email]:
#         allowed, reason = check_rate_limit(identifier, "magic_link_request")
#         if not allowed:
#             raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=reason)

#     result = await db.execute(select(User).where(User.email == payload.email))
#     user = result.scalar_one_or_none()

#     if not user:
#         user = User(email=payload.email)
#         db.add(user)
#         await db.commit()
#         await db.refresh(user)

#     token = await create_magic_link(db, user)
#     send_magic_link(user.email, token)
#     return {"message": "Magic link sent"}


# @auth_router.post("/magic-link/verify")
# async def verify_magic_link(payload: MagicLinkVerify, request: Request, db: AsyncSession = Depends(get_db)):
#     client_ip = request.client.host
#     validate_token_format(payload.token)

#     allowed, reason = check_rate_limit(client_ip, "magic_link_verify")
#     if not allowed:
#         raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=reason)

#     user_id = await verify_magic_token(db, payload.token)
#     if not user_id:
#         raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid or expired token.")

#     return {"message": "Authenticated", "user_id": user_id}



# ── OTP ────────────────────────────────────────────────────────────────

@auth_router.post("/otp/request")
async def request_otp(
    payload: OTPRequest, request: Request,
    background_tasks: BackgroundTasks, db: AsyncSession = Depends(get_db),
):
    _enforce("otp_request", request.client.host, payload.email)
    user = await _get_or_create_user(db, payload.email)
    code = await create_otp(db, user)
    background_tasks.add_task(send_safely, send_otp, user.email, code)
    return {"message": "OTP sent to your email"}


@auth_router.post("/otp/verify", response_model=LoginResponse)
async def verify_otp_route(
    payload: OTPVerify, request: Request, response: Response,
    db: AsyncSession = Depends(get_db),
):
    validate_otp_format(payload.code)
    _enforce("otp_verify", request.client.host, payload.email)

    user_id = await verify_otp(db, payload.email, payload.code)
    if not user_id:
        raise HTTPException(status_code=400, detail="Invalid or expired OTP.")

    result = await login_user_by_id(db, user_id)
    set_auth_cookie(response, result["access_token"])
    return result

# ── Email verification (password signups) ──────────────────────────────

@auth_router.get("/verify-email")
async def verify_email_link(token: str, db: AsyncSession = Depends(get_db)):
    """The link in the verification email lands here, then bounces to the frontend."""
    try:
        await verify_email(db, token)
    except HTTPException:
        return RedirectResponse(f"{FRONTEND_URL}/verification-success?status=failed", status_code=303)
    return RedirectResponse(f"{FRONTEND_URL}/verification-success", status_code=303)

@auth_router.post("/resend-verification")
async def resend_verification(
    payload: ResendVerificationRequest, request: Request,
    background_tasks: BackgroundTasks, db: AsyncSession = Depends(get_db),
):
    _enforce("resend_verification", request.client.host, payload.email)
    result = await db.execute(select(User).where(User.email == payload.email))
    user = result.scalar_one_or_none()
    if user and not user.is_verified:
        token = create_email_verification_token(user.email)
        background_tasks.add_task(send_safely, send_verification_email, user.email, user.first_name, token)
    return {"message": "If that account exists and isn't verified, a new link has been sent."}


# ── Password reset ─────────────────────────────────────────────────────

@auth_router.post("/forgot-password")
async def forgot_password(
    payload: ForgotPasswordRequest, request: Request,
    background_tasks: BackgroundTasks, db: AsyncSession = Depends(get_db),
):
    _enforce("password_reset_request", request.client.host, payload.email)
    result = await db.execute(select(User).where(User.email == payload.email))
    user = result.scalar_one_or_none()
    if user:
        token = create_password_reset_token(user.email, user.hashed_password)
        background_tasks.add_task(send_safely, send_password_reset_email, user.email, token)
    return {"message": "If that email is registered, a reset link has been sent."}


@auth_router.post("/reset-password")
async def reset_password_route(
    payload: ResetPasswordRequest, request: Request, db: AsyncSession = Depends(get_db),
):
    _enforce("password_reset", request.client.host)
    validate_password_strength(payload.new_password)
    await reset_password(db, payload.token, payload.new_password)
    return {"message": "Password updated. You can now log in."}


# @auth_router.post("/otp/request")
# async def request_otp(payload: OTPRequest, request: Request, db: AsyncSession = Depends(get_db)):
#     client_ip = request.client.host
#     validate_email_format(payload.email)

#     for identifier in [client_ip, payload.email]:
#         allowed, reason = check_rate_limit(identifier, "otp_request")
#         if not allowed:
#             raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=reason)

#     result = await db.execute(select(User).where(User.email == payload.email))
#     user = result.scalar_one_or_none()

#     if not user:
#         user = User(email=payload.email)
#         db.add(user)
#         await db.commit()
#         await db.refresh(user)

#     code = await create_otp(db, user)
#     send_otp(user.email, code)
#     return {"message": "OTP sent to your email"}


# @auth_router.post("/otp/verify")
# async def verify_otp_route(payload: OTPVerify, request: Request, db: AsyncSession = Depends(get_db)):
#     client_ip = request.client.host
#     validate_email_format(payload.email)
#     validate_otp_format(payload.code)

#     for identifier in [client_ip, payload.email]:
#         allowed, reason = check_rate_limit(identifier, "otp_verify")
#         if not allowed:
#             raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=reason)

#     user_id = await verify_otp(db, payload.email, payload.code)
#     if not user_id:
#         raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid or expired OTP.")

#     return {"message": "Authenticated", "user_id": user_id}

# WITHOUT RATE LIMITING PLUGGED IN
# from fastapi import APIRouter, Depends, HTTPException
# from sqlalchemy.ext.asyncio import AsyncSession
# from sqlalchemy.future import select
# from app.api.v1.models.user import User
# from app.api.v1.schemas.auth import MagicLinkRequest, MagicLinkVerify, OTPRequest, OTPVerify
# from app.api.v1.services.auth import create_magic_link, verify_magic_token, create_otp, verify_otp
# from app.utils.emails import send_magic_link, send_otp
# from app.db.database import get_db

# auth_router = APIRouter()


# @auth_router.post("/magic-link")
# async def request_magic_link(payload: MagicLinkRequest, db: AsyncSession = Depends(get_db)):
#     result = await db.execute(select(User).where(User.email == payload.email))
#     user = result.scalar_one_or_none()
#     if not user:
#         user = User(email=payload.email)
#         db.add(user)
#         await db.commit()
#         await db.refresh(user)

#     token = await create_magic_link(db, user)
#     send_magic_link(user.email, token)

#     return {"message": "Magic link sent"}

# @auth_router.post("/verify")
# async def verify_link(payload: MagicLinkVerify, db: AsyncSession = Depends(get_db)):
#     user_id = await verify_magic_token(db, payload.token)

#     if not user_id:
#         raise HTTPException(status_code=400, detail="Invalid or expired token")

#     return {"message": "Authenticated", "user_id": user_id}

# @auth_router.post("/otp/request")
# async def request_otp(payload: OTPRequest, db: AsyncSession = Depends(get_db)):
#     result = await db.execute(select(User).where(User.email == payload.email))
#     user = result.scalar_one_or_none()

#     if not user:
#         user = User(email=payload.email)
#         db.add(user)
#         await db.commit()
#         await db.refresh(user)

#     code = await create_otp(db, user)
#     send_otp(user.email, code)

#     return {"message": "OTP sent to your email"}


# @auth_router.post("/otp/verify")
# async def verify_otp_route(payload: OTPVerify, db: AsyncSession = Depends(get_db)):
#     user_id = await verify_otp(db, payload.email, payload.code)

#     if not user_id:
#         raise HTTPException(status_code=400, detail="Invalid orexpired OTP")

#     return {"message": "Authenticated", "user_id": user_id}

