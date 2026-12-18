from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from fastapi import HTTPException, status
from app.api.v1.models.user import User
from app.api.v1.schemas.user import UserBaseCreate
from app.core.security import hash_password, verify_password, create_access_token, decode_typed_token, password_fingerprint
from datetime import timedelta, datetime
import os
from typing import Optional

ACCESS_TOKEN_EXPIRE_MINUTES = int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", 60))


async def get_users(db: AsyncSession):
    result = await db.execute(select(User))
    return result.scalars().all()


async def register(db: AsyncSession, user: UserBaseCreate):
    result = await db.execute(select(User).where(User.email == user.email))
    if result.scalar_one_or_none():
        raise HTTPException(status_code=400, detail="Email already registered.")

    new_user = User(
        email=user.email,
        username=user.username,
        first_name=user.first_name,
        last_name=user.last_name,
        phone_number=user.phone_number,
        hashed_password=hash_password(user.password)
    )
    try:
        db.add(new_user)
        await db.commit()
        await db.refresh(new_user)
        return new_user
    except Exception:
        await db.rollback()
        raise


# async def register(db: AsyncSession, user: UserBaseCreate):
#     result = await db.execute(select(User).where(User.email == user.email))
#     existing = result.scalar_one_or_none()
#     if existing:
#         raise HTTPException(status_code=400, detail="Email already registered.")

#     data = user.model_dump()
#     data["hashed_password"] = hash_password(data.pop("password"))
#     new_user = User(**data)
#     try:
#         db.add(new_user)
#         await db.commit()
#         await db.refresh(new_user)
#         return new_user
#     except Exception:
#         await db.rollback()
#         raise


async def login_user(db: AsyncSession, email: str, password: str) -> dict:
    result = await db.execute(select(User).where(User.email == email))
    user = result.scalar_one_or_none()

    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password."
        )
    if not user.hashed_password:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="This account uses magic link or OTP. No password set."
        )
    if not verify_password(password, user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password."
        )
    if not user.is_verified:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Account not verified. Please verify your email first."
        )
    return await build_login_response(db, user)

async def build_login_response(db: AsyncSession, user: User) -> dict:
    user.is_logged_in = True
    user.last_login = datetime.utcnow()
    await db.commit()

    token = create_access_token(
        data={"sub": user.email, "role": user.role.value},
        expires_delta=timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES),
    )
    return {
        "access_token": token,
        "token_type": "bearer",
        "user_id": user.id,
        "role": user.role,
        "first_name": user.first_name,
        "last_name": user.last_name,
        "username": user.username,
        "email": user.email,
    }

async def logout_user(db: AsyncSession, user: User) -> dict:
    user.is_logged_in = False
    await db.commit()
    return {"message": "Logged out successfully."}


async def complete_onboarding(db: AsyncSession, user: User, data) -> User:
    user.username = data.username
    user.first_name = data.first_name
    user.last_name = data.last_name
    user.phone_number = data.phone_number

    if data.password:
        user.hashed_password = hash_password(data.password)

    user.updated_at = datetime.utcnow()
    await db.commit()
    await db.refresh(user)
    return user

async def _get_user_by_email(db: AsyncSession, email: str) -> Optional[User]:
    result = await db.execute(select(User).where(User.email == email))
    return result.scalar_one_or_none()


async def login_user_by_id(db: AsyncSession, user_id: str) -> dict:
    """Used by magic link and OTP: proving inbox access also verifies the email."""
    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=400, detail="Account not found.")
    user.is_verified = True
    return await build_login_response(db, user)


async def verify_email(db: AsyncSession, token: str) -> User:
    payload = decode_typed_token(token, "email_verification")
    user = await _get_user_by_email(db, payload["sub"]) if payload else None
    if not user:
        raise HTTPException(status_code=400, detail="Invalid or expired verification link.")
    if not user.is_verified:
        user.is_verified = True
        await db.commit()
    return user


async def reset_password(db: AsyncSession, token: str, new_password: str) -> None:
    payload = decode_typed_token(token, "password_reset")
    user = await _get_user_by_email(db, payload["sub"]) if payload else None
    if not user or payload.get("pwd") != password_fingerprint(user.hashed_password):
        raise HTTPException(status_code=400, detail="Invalid or expired reset link.")

    user.hashed_password = hash_password(new_password)
    user.is_verified = True          # they proved inbox access
    user.is_logged_in = False
    user.updated_at = datetime.utcnow()
    await db.commit()