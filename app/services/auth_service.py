
import secrets
from uuid import UUID

from fastapi import HTTPException
from pwdlib import PasswordHash
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from pydantic import BaseModel
from app.core.config import settings
from app.models.user import User
from app.core.security import (
    create_token_pair,
    decode_access_token,
)

class Register(BaseModel):
    email: str
    name: str
    password: str
    
class Login(BaseModel):
    email: str
    password: str
    

pwd = PasswordHash.recommended()
_DUMMY_PASSWORD_HASH = pwd.hash(secrets.token_urlsafe(64))



async def register_user(
    payload : Register,
    db: AsyncSession,
) -> dict:

    email = str(payload.email).lower().strip()

    try:
        await db.execute(
            text("SELECT pg_advisory_xact_lock(748291)")
        )

        existing = await db.scalar(
            select(User).where(User.email == email)
        )

        if existing:
            raise HTTPException(
                status_code=409,
                detail="Email already registered",
            )

        bootstrap_secret = getattr(payload, "bootstrap_secret", None)
        active_admin_count = await db.scalar(
            select(func.count())
            .select_from(User)
            .where(
                User.role == "ADMIN",
                User.is_active.is_(True),
            )
        )
        can_create_admin = (
            active_admin_count == 0
            and settings.BOOTSTRAP_ADMIN_SECRET is not None
            and bootstrap_secret is not None
            and secrets.compare_digest(
                bootstrap_secret,
                settings.BOOTSTRAP_ADMIN_SECRET,
            )
        )

        user = User(
            email=email,
            name=payload.name.strip(),
            password_hash=pwd.hash(payload.password),
            role="ADMIN" if can_create_admin else "MEMBER",
            is_active=can_create_admin,
        )

        db.add(user)

        await db.flush()

        await db.commit()
        await db.refresh(user)

        return {
            "success": True,
            "message": (
                "Registration successful"
                if can_create_admin
                else "Registration successful. Waiting for admin approval."
            ),
            "data": {
                "user_id": str(user.id),
                "email": user.email,
                "name": user.name,
                "role": user.role,
                "is_active": user.is_active,
            },
        }

    except HTTPException:
        await db.rollback()
        raise

    except IntegrityError:
        await db.rollback()

        raise HTTPException(
            status_code=409,
            detail="Email already registered",
        )

    except Exception:
        await db.rollback()
        raise


async def login_user(
    payload: Login,
    db: AsyncSession,
) -> dict:

    email = str(payload.email).lower().strip()

    user = await db.scalar(
        select(User).where(User.email == email)
    )

    password_hash = user.password_hash if user else _DUMMY_PASSWORD_HASH
    password_valid = pwd.verify(payload.password, password_hash)

    if not user or not password_valid or not user.is_active:
        raise HTTPException(
            status_code=401,
            detail="Invalid email or password",
        )

    tokens = create_token_pair(user.id)

    return {
        "success": True,
        "message": "Login successful",
        "data": {
            "user_id": str(user.id),
            "email": user.email,
            "name": user.name,
            "role": user.role,
            "is_active": user.is_active,
            **tokens,
        },
    }


async def refresh_access_token(
    refresh_token: str,
    db: AsyncSession,
) -> dict:

    try:
        payload = decode_access_token(refresh_token, "refresh")
        user_id = payload["sub"]
    except Exception:
        raise HTTPException(
            status_code=401,
            detail="Invalid or expired refresh token",
        )

    user = await db.scalar(
        select(User).where(User.id == user_id)
    )

    if not user or not user.is_active:
        raise HTTPException(
            status_code=401,
            detail="Account is unavailable",
        )

    # Issue a new pair of tokens.
    tokens = create_token_pair(user.id)

    return {
        "success": True,
        "message": "Token refreshed successfully",
        "data": {
            "user_id": str(user.id),
            **tokens,
        },
    }



async def change_user_status(
    user_id: UUID,
    is_active: bool,
    db: AsyncSession,
) -> User:

    user = await db.scalar(
        select(User).where(User.id == user_id)
    )

    if not user:
        raise HTTPException(
            status_code=404,
            detail="User not found",
        )

    user.is_active = is_active

    await db.commit()
    await db.refresh(user)

    return user


async def change_user_role(
    user_id: UUID,
    role: str,
    db: AsyncSession,
) -> User:

    if role not in ("ADMIN", "MEMBER"):
        raise HTTPException(
            status_code=400,
            detail="Invalid role",
        )

    user = await db.scalar(
        select(User).where(User.id == user_id)
    )

    if not user:
        raise HTTPException(
            status_code=404,
            detail="User not found",
        )

    user.role = role

    await db.commit()
    await db.refresh(user)

    return user
