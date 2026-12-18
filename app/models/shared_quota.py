
import uuid

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    ForeignKey,
    Index,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, UUIDMixin, TimestampMixin


class SharedQuota(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "shared_quota"

    __table_args__ = (
        UniqueConstraint(
            "server_id",
            "drive_id",
            name="uq_shared_quota_server_drive",
        ),
        CheckConstraint(
            "allocated_bytes >= 0",
            name="ck_shared_quota_allocated_nonnegative",
        ),
        CheckConstraint(
            "used_bytes >= 0",
            name="ck_shared_quota_used_nonnegative",
        ),
        CheckConstraint(
            "used_bytes <= allocated_bytes",
            name="ck_shared_quota_used_lte_allocated",
        ),
        Index("ix_shared_quota_drive_id", "drive_id"),
    )

    server_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("server.id", ondelete="RESTRICT"),
        nullable=False,
    )

    drive_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("server_drive.id", ondelete="RESTRICT"),
        nullable=False,
    )

    allocated_bytes: Mapped[int] = mapped_column(
        BigInteger,
        nullable=False,
        default=0,
    )

    used_bytes: Mapped[int] = mapped_column(
        BigInteger,
        nullable=False,
        default=0,
    )
