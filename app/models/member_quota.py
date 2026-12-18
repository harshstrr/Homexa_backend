
import uuid

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    ForeignKey,
    Index,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, UUIDMixin, TimestampMixin


class MemberQuota(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "member_quota"

    __table_args__ = (
        UniqueConstraint(
            "server_id",
            "user_id",
            name="uq_member_quota_server_user",
        ),
        CheckConstraint(
            "allocated_bytes >= 0",
            name="ck_member_quota_allocated_nonnegative",
        ),
        CheckConstraint(
            "used_bytes >= 0",
            name="ck_member_quota_used_nonnegative",
        ),
        CheckConstraint(
            "used_bytes <= allocated_bytes",
            name="ck_member_quota_used_lte_allocated",
        ),
        CheckConstraint(
            "status IN ('active', 'suspended')",
            name="ck_member_quota_status",
        ),
        Index("ix_member_quota_drive_id", "drive_id"),
        Index("ix_member_quota_user_id", "user_id"),
    )

    server_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("server.id", ondelete="RESTRICT"),
        nullable=False,
    )

    drive_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("server_drive.id", ondelete="RESTRICT"),
        nullable=False,
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )

    allocated_bytes: Mapped[int] = mapped_column(
        BigInteger,
        nullable=False,
        default=0,
    )


    reserved_bytes: Mapped[int] = mapped_column(
        BigInteger,
        nullable=False,
        default=0,
        server_default="0",
    )
    
    used_bytes: Mapped[int] = mapped_column(
        BigInteger,
        nullable=False,
        default=0,
    )

    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="active",
    )
