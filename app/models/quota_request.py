
import uuid

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    ForeignKey,
    Index,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, UUIDMixin, TimestampMixin


class QuotaRequest(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "quota_request"

    __table_args__ = (
        CheckConstraint(
            "requested_bytes > 0",
            name="ck_quota_request_positive",
        ),
        CheckConstraint(
            "status IN ('pending', 'approved', 'rejected', 'cancelled')",
            name="ck_quota_request_status",
        ),
        Index(
            "ix_quota_request_user_status",
            "user_id",
            "status",
        ),
        Index(
            "ix_quota_request_status_created",
            "status",
            "created_at",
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

    requested_bytes: Mapped[int] = mapped_column(
        BigInteger,
        nullable=False,
    )

    approved_bytes: Mapped[int | None] = mapped_column(
        BigInteger,
        nullable=True,
    )

    approved_drive_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("server_drive.id", ondelete="RESTRICT"),
        nullable=True,
    )

    reviewed_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=True,
    )

    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="pending",
    )

    note: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )
