
import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    Float,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, UUIDMixin, TimestampMixin


class ExternalDownload(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "external_download"

    __table_args__ = (
        CheckConstraint(
            "status IN ('queued', 'downloading', 'completed', 'failed', 'cancelled')",
            name="ck_external_download_status",
        ),
        CheckConstraint(
            "downloaded_bytes >= 0",
            name="ck_external_download_downloaded_nonnegative",
        ),
        CheckConstraint(
            "total_bytes IS NULL OR total_bytes >= 0",
            name="ck_external_download_total_nonnegative",
        ),
        CheckConstraint(
            "progress >= 0 AND progress <= 100",
            name="ck_external_download_progress",
        ),
        Index(
            "ix_external_download_status_created",
            "status",
            "created_at",
        ),
        Index(
            "ix_external_download_user_created",
            "user_id",
            "created_at",
        ),
        Index(
            "ix_external_download_server_status",
            "server_id",
            "status",
        ),
    )

    server_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("server.id", ondelete="RESTRICT"),
        nullable=False,
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )

    drive_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("server_drive.id", ondelete="RESTRICT"),
        nullable=False,
    )

    member_quota_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("member_quota.id", ondelete="RESTRICT"),
        nullable=False,
    )

    file_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("file.id", ondelete="SET NULL"),
        nullable=True,
    )

    url: Mapped[str] = mapped_column(
        Text,
        nullable=False,
    )

    scope: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="private",
    )

    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="queued",
        index=True,
    )

    filename: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
    )

    mime_type: Mapped[str | None] = mapped_column(
        String(150),
        nullable=True,
    )

    downloaded_bytes: Mapped[int] = mapped_column(
        BigInteger,
        nullable=False,
        default=0,
        server_default="0",
    )

    total_bytes: Mapped[int | None] = mapped_column(
        BigInteger,
        nullable=True,
    )

    progress: Mapped[float] = mapped_column(
        Float,
        nullable=False,
        default=0.0,
        server_default="0",
    )

    error_message: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    finished_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    attempts: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default="0",
    )
