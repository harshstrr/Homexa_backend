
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


class QuotaTx(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "quota_tx"

    __table_args__ = (
        CheckConstraint(
            "amount_bytes >= 0",
            name="ck_quota_tx_amount_nonnegative",
        ),
        CheckConstraint(
            "previous_bytes >= 0 AND new_bytes >= 0",
            name="ck_quota_tx_values_nonnegative",
        ),
        Index("ix_quota_tx_server_id", "server_id"),
        Index("ix_quota_tx_created_at", "created_at"),
        Index("ix_quota_tx_member_quota_id", "member_quota_id"),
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
        ForeignKey("member_quota.id", ondelete="SET NULL"),
        nullable=True,
    )

    shared_quota_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("shared_quota.id", ondelete="SET NULL"),
        nullable=True,
    )

    actor_user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )

    transaction_type: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
    )

    amount_bytes: Mapped[int] = mapped_column(
        BigInteger,
        nullable=False,
    )

    previous_bytes: Mapped[int] = mapped_column(
        BigInteger,
        nullable=False,
    )

    new_bytes: Mapped[int] = mapped_column(
        BigInteger,
        nullable=False,
    )

    note: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )
