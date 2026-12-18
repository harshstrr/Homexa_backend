
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, EmailStr, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import db
from app.models.user import User
from app.services import auth_service
from app.core.security import get_current_user

router = APIRouter(prefix="/auth", tags=["Authentication"])



# -------------------------
# Request schemas
# -------------------------

class RegisterRequest(BaseModel):
    email: EmailStr
    name: str = Field(min_length=1, max_length=120)
    password: str = Field(min_length=10, max_length=128)
    bootstrap_secret: str | None = Field(default=None, max_length=256)

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Name must not be empty")
        return value

    @field_validator("password")
    @classmethod
    def validate_password(cls, value: str) -> str:
        if not any(character.isupper() for character in value):
            raise ValueError("Password must contain an uppercase letter")
        if not any(character.islower() for character in value):
            raise ValueError("Password must contain a lowercase letter")
        if not any(character.isdigit() for character in value):
            raise ValueError("Password must contain a digit")
        if not any(not character.isalnum() for character in value):
            raise ValueError("Password must contain a symbol")
        return value


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class RefreshRequest(BaseModel):
    refresh_token: str


class UserStatusRequest(BaseModel):
    is_active: bool


class UserRoleRequest(BaseModel):
    role: str = Field(pattern="^(ADMIN|MEMBER)$")


# -------------------------
# Authentication dependencies
# -------------------------



async def get_current_admin(
    current_user: User = Depends(get_current_user),
) -> User:
    if current_user.role != "ADMIN":
        raise HTTPException(
            status_code=403,
            detail="Administrator access required",
        )

    return current_user


# -------------------------
# Public routes
# -------------------------

@router.post("/register")
async def register(
    payload: RegisterRequest,
    database: AsyncSession = Depends(db),
):
    return await auth_service.register_user(payload, database)


@router.post("/login")
async def login(
    payload: LoginRequest,
    database: AsyncSession = Depends(db),
):
    return await auth_service.login_user(payload, database)


@router.post("/refresh")
async def refresh_token(
    payload: RefreshRequest,
    database: AsyncSession = Depends(db),
):
    return await auth_service.refresh_access_token(
        payload.refresh_token,
        database,
    )


# -------------------------
# Authenticated user routes
# -------------------------

@router.get("/me")
async def get_me(
    current_user: User = Depends(get_current_user),
):
    return {
        "success": True,
        "message": "User fetched successfully",
        "data": {
            "user_id": str(current_user.id),
            "name": current_user.name,
            "email": current_user.email,
            "role": current_user.role,
            "is_active": current_user.is_active,
            "avatar_path": current_user.avatar_path,
        },
    }


# -------------------------
# Admin-only routes
# -------------------------

@router.get("/members")
async def get_members(
    database: AsyncSession = Depends(db),
    admin: User = Depends(get_current_admin),
):
    result = await database.scalars(
        select(User).order_by(User.created_at.desc())
    )

    users = result.all()

    return {
        "success": True,
        "message": "Members fetched successfully",
        "data": [
            {
                "user_id": str(user.id),
                "name": user.name,
                "email": user.email,
                "role": user.role,
                "is_active": user.is_active,
                "created_at": user.created_at,
            }
            for user in users
        ],
    }


@router.patch("/members/{user_id}/status")
async def update_member_status(
    user_id: UUID,
    payload: UserStatusRequest,
    database: AsyncSession = Depends(db),
    admin: User = Depends(get_current_admin),
):
    if user_id == admin.id and not payload.is_active:
        raise HTTPException(
            status_code=400,
            detail="You cannot deactivate your own account",
        )

    if not payload.is_active:
        target = await database.scalar(
            select(User).where(User.id == user_id)
        )
        if target and target.role == "ADMIN" and target.is_active:
            active_admin_count = await database.scalar(
                select(func.count())
                .select_from(User)
                .where(
                    User.role == "ADMIN",
                    User.is_active.is_(True),
                )
            )
            if active_admin_count <= 1:
                raise HTTPException(
                    status_code=400,
                    detail="Cannot deactivate the last active administrator",
                )

    user = await auth_service.change_user_status(
        user_id,
        payload.is_active,
        database,
    )

    return {
        "success": True,
        "message": "Member status updated successfully",
        "data": {
            "user_id": str(user.id),
            "is_active": user.is_active,
        },
    }


@router.patch("/members/{user_id}/role")
async def update_member_role(
    user_id: UUID,
    payload: UserRoleRequest,
    database: AsyncSession = Depends(db),
    admin: User = Depends(get_current_admin),
):
    if user_id == admin.id and payload.role != "ADMIN":
        raise HTTPException(
            status_code=400,
            detail="You cannot remove your own administrator role",
        )

    if payload.role != "ADMIN":
        admin_count = await database.scalar(
            select(func.count())
            .select_from(User)
            .where(
                User.role == "ADMIN",
                User.is_active.is_(True),
            )
        )

        target = await database.scalar(
            select(User).where(User.id == user_id)
        )

        if (
            target
            and target.role == "ADMIN"
            and target.is_active
            and admin_count <= 1
        ):
            raise HTTPException(
                status_code=400,
                detail="Cannot remove the last active administrator",
            )

    user = await auth_service.change_user_role(
        user_id,
        payload.role,
        database,
    )

    return {
        "success": True,
        "message": "Member role updated successfully",
        "data": {
            "user_id": str(user.id),
            "role": user.role,
        },
    }
