from typing import Literal

from sqlalchemy import Boolean, String, BigInteger
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, UUIDMixin, TimestampMixin


class User(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "users"

    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    
    password_hash: Mapped[str] = mapped_column(String(255))
    
    name: Mapped[str] = mapped_column(String(120))
    
    role: Mapped[Literal["ADMIN", "MEMBER"]] = mapped_column(String(20), default="MEMBER", nullable=False)
    
    avatar_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    
