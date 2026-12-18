
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.server import Server
from app.models.server_drive import ServerDrive
from app.models.member_quota import MemberQuota
from app.models.quota_request import QuotaRequest
from app.models.quota_tx import QuotaTx

from app.services.quota_service import (
    validate_allocation,
)


async def request_member_quota(
    user_id: UUID,
    server_id: UUID,
    requested_bytes: int,
    db: AsyncSession,
    note: str | None = None,
) -> QuotaRequest:
    """
    Submit a private storage request.

    Pending requests do not reserve storage.
    """

    if requested_bytes <= 0:
        raise ValueError("Requested storage must be greater than zero.")

    # Serialize request creation for this server.
    server = await db.scalar(
        select(Server)
        .where(Server.id == server_id)
        .with_for_update()
    )

    if server is None:
        raise ValueError("Server not found.")

    if not server.is_active:
        raise ValueError("Server is inactive.")

    pending_request = await db.scalar(
        select(QuotaRequest.id).where(
            QuotaRequest.server_id == server_id,
            QuotaRequest.user_id == user_id,
            QuotaRequest.status == "pending",
        ).limit(1)
    )

    if pending_request is not None:
        raise ValueError("You already have a pending quota request.")

    request = QuotaRequest(
        server_id=server_id,
        user_id=user_id,
        requested_bytes=requested_bytes,
        status="pending",
        note=note,
    )

    db.add(request)

    try:
        await db.commit()
        await db.refresh(request)
    except Exception:
        await db.rollback()
        raise

    return request


async def review_quota_request(
    request_id: UUID,
    admin_user_id: UUID,
    db: AsyncSession,
    approve: bool,
    approved_bytes: int | None = None,
    drive_id: UUID | None = None,
    note: str | None = None,
) -> QuotaRequest:
    """
    Admin approves or rejects a private storage request.

    Approval adds the approved amount to the member's allocation.
    Rejection does not change any allocation.
    """

    request = await db.scalar(
        select(QuotaRequest)
        .where(QuotaRequest.id == request_id)
        .with_for_update()
    )

    if request is None:
        raise ValueError("Quota request not found.")

    if request.status != "pending":
        raise ValueError("This request has already been reviewed.")

    if not approve:
        request.status = "rejected"
        request.reviewed_by = admin_user_id

        if note is not None:
            request.note = note

        try:
            await db.commit()
            await db.refresh(request)
        except Exception:
            await db.rollback()
            raise

        return request

    if approved_bytes is None or approved_bytes <= 0:
        raise ValueError("Approved storage must be greater than zero.")

    if drive_id is None:
        raise ValueError("A physical drive must be selected.")

    # Lock the server so all allocation operations for it serialize.
    server = await db.scalar(
        select(Server)
        .where(Server.id == request.server_id)
        .with_for_update()
    )

    if server is None or not server.is_active:
        raise ValueError("Server is unavailable.")

    # Lock the selected physical drive.
    drive = await db.scalar(
        select(ServerDrive)
        .where(
            ServerDrive.id == drive_id,
            ServerDrive.server_id == request.server_id,
        )
        .with_for_update()
    )

    if drive is None or not drive.is_available:
        raise ValueError("Selected drive is unavailable.")

    # Check the member's existing allocation.
    quota = await db.scalar(
        select(MemberQuota)
        .where(
            MemberQuota.server_id == request.server_id,
            MemberQuota.user_id == request.user_id,
        )
        .with_for_update()
    )

    if quota is not None:
        if quota.drive_id != drive_id:
            raise ValueError(
                "This member already has an allocation on another drive. "
                "Move the existing allocation using a separate migration "
                "operation before assigning another drive."
            )

        if quota.status != "active":
            raise ValueError("Member storage allocation is suspended.")

    # Validate available space while the server and drive are locked.
    await validate_allocation(
        drive_id=drive_id,
        requested_bytes=approved_bytes,
        db=db,
    )

    previous_bytes = quota.allocated_bytes if quota else 0
    new_bytes = previous_bytes + approved_bytes

    if quota is None:
        quota = MemberQuota(
            server_id=request.server_id,
            drive_id=drive_id,
            user_id=request.user_id,
            allocated_bytes=approved_bytes,
            used_bytes=0,
            status="active",
        )
        db.add(quota)
        await db.flush()
    else:
        quota.allocated_bytes = new_bytes

    transaction = QuotaTx(
        server_id=request.server_id,
        drive_id=drive_id,
        member_quota_id=quota.id,
        shared_quota_id=None,
        actor_user_id=admin_user_id,
        transaction_type="allocate",
        amount_bytes=approved_bytes,
        previous_bytes=previous_bytes,
        new_bytes=new_bytes,
        note=note or "Member quota request approved",
    )

    db.add(transaction)

    request.status = "approved"
    request.approved_bytes = approved_bytes
    request.approved_drive_id = drive_id
    request.reviewed_by = admin_user_id

    if note is not None:
        request.note = note

    try:
        await db.commit()
        await db.refresh(request)
    except Exception:
        await db.rollback()
        raise

    return request


async def cancel_quota_request(
    request_id: UUID,
    user_id: UUID,
    db: AsyncSession,
) -> QuotaRequest:
    """Allow a member to cancel their own pending request."""

    request = await db.scalar(
        select(QuotaRequest)
        .where(
            QuotaRequest.id == request_id,
            QuotaRequest.user_id == user_id,
        )
        .with_for_update()
    )

    if request is None:
        raise ValueError("Quota request not found.")

    if request.status != "pending":
        raise ValueError("Only pending requests can be cancelled.")

    request.status = "cancelled"

    try:
        await db.commit()
        await db.refresh(request)
    except Exception:
        await db.rollback()
        raise

    return request


async def adjust_member_allocation(
    quota_id: UUID,
    admin_user_id: UUID,
    new_allocated_bytes: int,
    db: AsyncSession,
    note: str | None = None,
) -> MemberQuota:
    """
    Admin changes an existing member allocation.

    Decreasing an allocation below used storage is prohibited.
    """

    if new_allocated_bytes < 0:
        raise ValueError("Allocation cannot be negative.")

    quota = await db.scalar(
        select(MemberQuota)
        .where(MemberQuota.id == quota_id)
        .with_for_update()
    )

    if quota is None:
        raise ValueError("Member allocation not found.")

    server = await db.scalar(
        select(Server)
        .where(Server.id == quota.server_id)
        .with_for_update()
    )

    if server is None or not server.is_active:
        raise ValueError("Server is unavailable.")

    drive = await db.scalar(
        select(ServerDrive)
        .where(ServerDrive.id == quota.drive_id)
        .with_for_update()
    )

    if drive is None or not drive.is_available:
        raise ValueError("Allocated drive is unavailable.")

    previous_bytes = quota.allocated_bytes

    if new_allocated_bytes < quota.used_bytes:
        raise ValueError(
            "Allocation cannot be lower than currently used storage."
        )

    difference = new_allocated_bytes - previous_bytes

    if difference == 0:
        return quota

    if difference > 0:
        await validate_allocation(
            drive_id=quota.drive_id,
            requested_bytes=difference,
            db=db,
        )

    quota.allocated_bytes = new_allocated_bytes

    transaction = QuotaTx(
        server_id=quota.server_id,
        drive_id=quota.drive_id,
        member_quota_id=quota.id,
        shared_quota_id=None,
        actor_user_id=admin_user_id,
        transaction_type="increase" if difference > 0 else "decrease",
        amount_bytes=abs(difference),
        previous_bytes=previous_bytes,
        new_bytes=new_allocated_bytes,
        note=note or "Admin adjusted member allocation",
    )

    db.add(transaction)

    try:
        await db.commit()
        await db.refresh(quota)
    except Exception:
        await db.rollback()
        raise

    return quota
