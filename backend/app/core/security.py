import logging
import secrets
import random
from datetime import datetime, timedelta, timezone
import os
from typing import Optional
from dotenv import load_dotenv
from fastapi import Depends, HTTPException, Request, Response
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials, OAuth2PasswordBearer
from starlette import status
from jose import JWTError, jwt
from sqlalchemy.ext.asyncio import AsyncSession
from passlib.context import CryptContext
import hashlib
from sqlalchemy.future import select

from app.api.v1.models.user import User
from app.db.database import get_db

logger = logging.getLogger(__name__)

load_dotenv()
SECRET_KEY = os.getenv("SECRET_KEY")
if not SECRET_KEY:
    raise ValueError("Secret key environment is not set")
ALGORITHM = os.getenv("ALGORITHM")
ACCESS_TOKEN_EXPIRE_MINUTES = int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", 60))
EMAIL_TOKEN_EXPIRE_MINUTES= int(os.getenv("EMAIL_TOKEN_EXPIRE_MINUTES", 1440))

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
# oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/users/login")
bearer_scheme = HTTPBearer(auto_error=False) # auto_error=False so it doesn't crash when no Bearer header

def create_access_token(data: dict, expires_delta: Optional[timedelta] = None) -> str:
    try:
        to_encode = data.copy()
        if expires_delta:
            expire = datetime.now(timezone.utc) + expires_delta
        else:
            expire = datetime.now(timezone.utc) + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
        
        to_encode.update({"exp": expire, "type": "access"})
        encoded_jwt = jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)
        return encoded_jwt
    except Exception as e:
        logger.error(f"Failed to create access token: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to create access token"
        )
    
def create_email_verification_token(email: str) -> str:
    try:
        expire = datetime.now(timezone.utc) + timedelta(minutes=EMAIL_TOKEN_EXPIRE_MINUTES)
        to_encode = {"exp": expire, "sub": email, "type": "email_verification"}
        return jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)
    except Exception as e:
        logger.error(f"Failed to create email verification token: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to create email verification token"
        )

# async def verify_email_token(token: str, db: AsyncSession) -> User:
#     payload = jwt.decode(token,SECRET_KEY, algorithms=[ALGORITHM])
#     email = payload.get("sub")
#     result = await db.execute(select(User).where(User.email == email))
#     user = result.scalar_one_or_none()
#     return user

def hash_password(password: str) -> str:
    return pwd_context.hash(password[:72])

def verify_password(plain_password: str, hashed_password: str) -> bool:
    return pwd_context.verify(plain_password[:72], hashed_password)

async def authenticate_user(db: AsyncSession, username: str, password: str):
    result = await db.execute(select(User).where(User.email == username))
    user = result.scalar_one_or_none()
    if not user:
        return False
    if not verify_password(password, user.hashed_password):
        return False
    return user

async def get_current_user(
    request: Request,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
    db: AsyncSession = Depends(get_db)
) -> User:
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials.",
        headers={"WWW-Authenticate": "Bearer"}
    )
    #Try bearer token first, fall back to cookie if not present
    token = None
    if credentials:
        token = credentials.credentials  # HTTPBearer extracts token from "Bearer <token>"
    else:
        token = request.cookies.get("access_token")

    if not token:
        raise credentials_exception

    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        if payload.get("type") != "access":
            raise credentials_exception
        email: str = payload.get("sub")
        if not email:
            raise credentials_exception
    except JWTError:
        raise credentials_exception

    result = await db.execute(select(User).where(User.email == email))
    user = result.scalar_one_or_none()
    if user is None:
        raise credentials_exception
    return user

def password_fingerprint(hashed_password: Optional[str]) -> str:
    """Ties a reset token to the current password so it dies after one use."""
    return hashlib.sha256((hashed_password or "").encode()).hexdigest()[:16]

def create_password_reset_token(email: str, hashed_password: Optional[str]) -> str:
    payload = {
        "sub": email,
        "type": "password_reset",
        "pwd": password_fingerprint(hashed_password),
        "exp": datetime.now(timezone.utc) + timedelta(minutes=30),
    }
    return jwt.encode(payload, SECRET_KEY, algorithm=ALGORITHM)

def decode_typed_token(token: str, expected_type: str) -> Optional[dict]:
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
    except JWTError:
        return None
    if payload.get("type") != expected_type or not payload.get("sub"):
        return None
    return payload


def set_auth_cookie(response: Response, token: str):
    response.set_cookie(
        key="access_token", value=token, httponly=True, secure=True,
        samesite="none", max_age=ACCESS_TOKEN_EXPIRE_MINUTES * 60,
    )

def get_current_verified_user(current_user: User = Depends(get_current_user)) -> User:
    if not current_user.is_verified:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Email not verified. Please verify your email to access this resource."
        )
    return current_user
def generate_magic_token() -> str:
    return secrets.token_urlsafe(32)

def get_expiry_time():
    minutes = int(os.getenv("MAGIC_LINK_EXPIRE_MINUTES", 15))
    return datetime.utcnow() + timedelta(minutes=minutes)

def generate_otp() -> str:
    return str(random.randint(100000, 999999)) # 6-digit code

def get_otp_expiry_time():
    minutes = int(os.getenv("OTP_EXPIRE_MINUTES", 10))
    return datetime.utcnow() + timedelta(minutes=minutes)



# def verify_email_token(token: str, db: Session) -> User:
#     try:
#         payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
#         if payload.get("type") != "email_verification":
#             raise HTTPException(
#                 status_code=status.HTTP_400_BAD_REQUEST,
#                 detail="Invalid token type"
#             )
        
#         email: str = payload.get("sub")
#         if email is None:
#             raise HTTPException(
#                 status_code=status.HTTP_400_BAD_REQUEST,
#                 detail="Invalid token"
#             )
        
#         user = db.query(User).filter(User.email == email).first()
#         if not user:
#             raise HTTPException(
#                 status_code=status.HTTP_404_NOT_FOUND,
#                 detail="User not found"
#             )
        
#         if user.is_verified:
#             raise HTTPException(
#                 status_code=status.HTTP_400_BAD_REQUEST,
#                 detail="Email already verified"
#             )
        
#         return user
        
#     except JWTError:
#         raise HTTPException(
#             status_code=status.HTTP_400_BAD_REQUEST,
#             detail="Invalid token"
#         )
    

# def _prepare_password(password: str) -> str:
#     """Hash with SHA-256 first to safely support passwords longer than 72 bytes."""
#     digest = hashlib.sha256(password.encode()).digest()
#     return base64.b64encode(digest).decode()


#GET_CURRENT_USER USING 0AUTH2BEARER.
# async def get_current_user(
#     token: str = Depends(oauth2_scheme),
#     db: AsyncSession = Depends(get_db)
# ) -> User:
#     credentials_exception = HTTPException(
#         status_code=status.HTTP_401_UNAUTHORIZED,
#         detail="Could not validate credentials.",
#         headers={"WWW-Authenticate": "Bearer"}
#     )
#     try:
#         payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
#         if payload.get("type") != "access":
#             raise credentials_exception
#         email: str = payload.get("sub")
#         if not email:
#             raise credentials_exception
#     except JWTError:
#         raise credentials_exception

#     result = await db.execute(select(User).where(User.email == email))
#     user = result.scalar_one_or_none()
#     if user is None:
#         raise credentials_exception
#     return user


# async def get_current_user(token: str = Depends(oauth2_scheme), db: AsyncSession = Depends(get_db)) -> User:
#     payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
#     email = payload.get("sub")
#     result = await db.execute(select(User).where(User.email == email))
#     user = result.scalar_one_or_none()
#     return user
# def get_current_user(token: str = Depends(oauth2_scheme), db: Session = Depends(get_db)) -> User:
#     try:
#         payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
      
#         if payload.get("type") != "access":
#             raise HTTPException(
#                 status_code=status.HTTP_401_UNAUTHORIZED,
#                 detail="Invalid token type",
#                 headers={"WWW-Authenticate": "Bearer"}
#             )
        
#         email: str = payload.get("sub")
#         if email is None:
#             raise HTTPException(
#                 status_code=status.HTTP_401_UNAUTHORIZED,
#                 detail="Invalid authentication credentials",
#                 headers={"WWW-Authenticate": "Bearer"}
#             )
     
#         user = db.query(User).filter(User.email == email).first()
#         if user is None:
#             raise HTTPException(
#                 status_code=status.HTTP_401_UNAUTHORIZED,
#                 detail="User not found",
#                 headers={"WWW-Authenticate": "Bearer"}
#             )
            
#         return user
        
#     except JWTError as e:
#         logger.error(f"JWT validation error: {e}")
#         raise HTTPException(
#             status_code=status.HTTP_401_UNAUTHORIZED,
#             detail="Invalid authentication credentials",
#             headers={"WWW-Authenticate": "Bearer"}
#         )
#     except Exception as e:
#         logger.error(f"Authentication error: {e}")
#         raise HTTPException(
#             status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
#             detail="Internal server error"
#         )
    