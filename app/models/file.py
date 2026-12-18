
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
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, UUIDMixin, TimestampMixin


class File(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "file"

    __table_args__ = (
        CheckConstraint(
            "size_bytes >= 0",
            name="ck_file_size_nonnegative",
        ),
        CheckConstraint(
            "scope IN ('private', 'shared')",
            name="ck_file_scope",
        ),
        CheckConstraint(
            """
            (
                scope = 'private'
                AND member_quota_id IS NOT NULL
                AND shared_quota_id IS NULL
                AND owner_user_id IS NOT NULL
            )
            OR
            (
                scope = 'shared'
                AND shared_quota_id IS NOT NULL
                AND member_quota_id IS NULL
            )
            """,
            name="ck_file_scope_quota",
        ),
        Index("ix_file_server_drive", "server_id", "drive_id"),
        Index("ix_file_owner_user", "owner_user_id"),
        Index("ix_file_parent_id", "parent_id"),
        Index("ix_file_scope", "scope"),
        Index("ix_file_uploaded_by", "uploaded_by_user_id"),
    )

    server_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("server.id", ondelete="RESTRICT"),
        nullable=False,
    )

    drive_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("server_drive.id", ondelete="RESTRICT"),
        nullable=False,
    )

    member_quota_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("member_quota.id", ondelete="RESTRICT"),
        nullable=True,
    )

    shared_quota_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("shared_quota.id", ondelete="RESTRICT"),
        nullable=True,
    )

    owner_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    uploaded_by_user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )

    parent_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("file.id", ondelete="SET NULL"),
        nullable=True,
    )

    name: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )

    original_name: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )

    storage_path: Mapped[str] = mapped_column(
        Text,
        nullable=False,
    )

    thumbnail_path: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    mime_type: Mapped[str | None] = mapped_column(
        String(150),
        nullable=True,
    )

    extension: Mapped[str | None] = mapped_column(
        String(20),
        nullable=True,
    )

    size_bytes: Mapped[int] = mapped_column(
        BigInteger,
        nullable=False,
        default=0,
    )

    checksum: Mapped[str | None] = mapped_column(
        String(128),
        nullable=True,
    )

    scope: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
    )

    is_directory: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
    )

    is_deleted: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
    )

    deleted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
