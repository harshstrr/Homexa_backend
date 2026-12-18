import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from typing import Literal
from uuid import UUID

import jwt

from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pwdlib import PasswordHash
from sqlalchemy.ext.asyncio import AsyncSession 
from sqlalchemy import select

from app.core.database import db


from app.core.config import (
    settings,
)
from app.models.user import User


def generate_otp() -> str:
    return f"{secrets.randbelow(100_000):06d}"


def hash_otp(otp: str) -> str:
    return hashlib.sha256(otp.encode()).hexdigest()


def verify_otp_hash(otp: str, otp_hash: str) -> bool:
    return secrets.compare_digest(
        hash_otp(otp),
        otp_hash,
    )


def generate_refresh_token() -> str:
    return secrets.token_urlsafe(64)


def hash_refresh_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def hash_password(password: str) -> str:
    return PasswordHash.recommended().hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    return PasswordHash.recommended().verify(password, password_hash)


def create_access_token(user_id: str | UUID) -> str:
    return _create_token(str(user_id), "access", timedelta(
        minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES
    ))


def create_refresh_token(user_id: str | UUID) -> str:
    return _create_token(str(user_id), "refresh", timedelta(
        days=settings.REFRESH_TOKEN_EXPIRE_DAYS
    ))


def create_token_pair(user_id: str | UUID) -> dict[str, str]:
    return {
        "access_token": create_access_token(user_id),
        "refresh_token": create_refresh_token(user_id),
        "token_type": "bearer",
    }


def _create_token(
    user_id: str,
    token_type: Literal["access", "refresh"],
    lifetime: timedelta,
) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": user_id,
        "type": token_type,
        "jti": secrets.token_urlsafe(32),
        "iat": now,
        "exp": now + lifetime,
    }
    return jwt.encode(
        payload,
        settings.JWT_SECRET_KEY,
        algorithm=settings.JWT_ALGORITHM,
    )


def decode_access_token(
    token: str,
    expected_type: Literal["access", "refresh"] = "access",
) -> dict:
    payload = jwt.decode(
        token,
        settings.JWT_SECRET_KEY,
        algorithms=[settings.JWT_ALGORITHM],
        options={
            "require": ["sub", "type", "iat", "exp", "jti"],
        },
    )
    if payload.get("type") != expected_type:
        raise ValueError(f"Invalid {expected_type} token")
    if not payload.get("sub"):
        raise ValueError("Invalid token subject")
    return payload


def refresh_expiry() -> datetime:
    return datetime.now(timezone.utc) + timedelta(
        days=settings.REFRESH_TOKEN_EXPIRE_DAYS
    )



bearer_scheme = HTTPBearer()

async def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(bearer_scheme),
    db: AsyncSession = Depends(db),
):
    try:
        payload = decode_access_token(credentials.credentials)
        user_id = payload.get("sub")

        if not user_id:
            raise ValueError("Invalid token")
        
        statement = select(User).where(
            User.id == user_id
        )

        result = await db.execute(statement)
        
        user = result.scalar_one_or_none()

        if not user:
            raise ValueError("User not found")

        if not user.is_active:
            raise ValueError("User account is inactive")

        return user

    except Exception:
        raise HTTPException(
            status_code=401,
            detail="Invalid or expired access token",
        )
