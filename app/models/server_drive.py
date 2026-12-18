
import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, UUIDMixin, TimestampMixin


class ServerDrive(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "server_drive"

    __table_args__ = (
        UniqueConstraint(
            "server_id",
            "mount_path",
            name="uq_server_drive_mount_path",
        ),
        UniqueConstraint(
            "server_id",
            "volume_id",
            name="uq_server_drive_volume_id",
        ),
        CheckConstraint(
            "total_bytes >= 0",
            name="ck_server_drive_total_nonnegative",
        ),
        CheckConstraint(
            "free_bytes >= 0",
            name="ck_server_drive_free_nonnegative",
        ),
        CheckConstraint(
            "used_bytes >= 0",
            name="ck_server_drive_used_nonnegative",
        ),
        CheckConstraint(
            "free_bytes <= total_bytes",
            name="ck_server_drive_free_lte_total",
        ),
        CheckConstraint(
            "used_bytes <= total_bytes",
            name="ck_server_drive_used_lte_total",
        ),
        Index("ix_server_drive_server_id", "server_id"),
        Index("ix_server_drive_available", "is_available"),
    )

    server_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("server.id", ondelete="RESTRICT"),
        nullable=False,
    )

    name: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
    )

    mount_path: Mapped[str] = mapped_column(
        String(500),
        nullable=False,
    )

    volume_id: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
    )

    filesystem: Mapped[str | None] = mapped_column(
        String(50),
        nullable=True,
    )

    total_bytes: Mapped[int] = mapped_column(
        BigInteger,
        nullable=False,
        default=0,
    )

    free_bytes: Mapped[int] = mapped_column(
        BigInteger,
        nullable=False,
        default=0,
    )

    used_bytes: Mapped[int] = mapped_column(
        BigInteger,
        nullable=False,
        default=0,
    )

    is_available: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
    )

    last_scanned_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
