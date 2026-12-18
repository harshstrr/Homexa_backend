
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.server_drive import ServerDrive
from app.models.member_quota import MemberQuota
from app.models.shared_quota import SharedQuota


# Default safety reserve: 10 GiB per physical volume.
# We can make this configurable through config.py later.
DEFAULT_SAFETY_RESERVE_BYTES = 10 * 1024**3


async def get_drive_quota_summary(
    drive_id: UUID,
    db: AsyncSession,
    safety_reserve_bytes: int = DEFAULT_SAFETY_RESERVE_BYTES,
) -> dict:
    """
    Calculate physical and Homexa storage accounting for one drive.

    OS free space includes unused portions of existing Homexa allocations.
    Therefore, subtract unused reservations when calculating physical headroom.
    """

    if safety_reserve_bytes < 0:
        raise ValueError("Safety reserve cannot be negative.")

    drive = await db.get(ServerDrive, drive_id)

    if drive is None:
        raise ValueError("Drive not found.")

    private_allocated = await db.scalar(
        select(func.coalesce(func.sum(MemberQuota.allocated_bytes), 0))
        .where(
            MemberQuota.drive_id == drive_id,
            MemberQuota.status == "active",
        )
    )

    private_used = await db.scalar(
        select(func.coalesce(func.sum(MemberQuota.used_bytes), 0))
        .where(
            MemberQuota.drive_id == drive_id,
            MemberQuota.status == "active",
        )
    )

    shared_allocated = await db.scalar(
        select(func.coalesce(func.sum(SharedQuota.allocated_bytes), 0))
        .where(SharedQuota.drive_id == drive_id)
    )

    shared_used = await db.scalar(
        select(func.coalesce(func.sum(SharedQuota.used_bytes), 0))
        .where(SharedQuota.drive_id == drive_id)
    )

    private_allocated = int(private_allocated or 0)
    private_used = int(private_used or 0)
    shared_allocated = int(shared_allocated or 0)
    shared_used = int(shared_used or 0)

    total_allocated = private_allocated + shared_allocated
    total_homexa_used = private_used + shared_used

    unused_reserved = max(
        total_allocated - total_homexa_used,
        0,
    )

    total_bytes = int(drive.total_bytes)
    free_bytes = int(drive.free_bytes)

    # Logical capacity remaining after reservations and safety reserve.
    logical_available = max(
        total_bytes - total_allocated - safety_reserve_bytes,
        0,
    )

    # Physical headroom after accounting for unused reservations.
    physical_available = max(
        free_bytes - unused_reserved - safety_reserve_bytes,
        0,
    )

    available_for_allocation = min(
        logical_available,
        physical_available,
    )

    return {
        "drive_id": drive.id,
        "drive_name": drive.name,
        "mount_path": drive.mount_path,
        "is_available": drive.is_available,

        "total_bytes": total_bytes,
        "os_free_bytes": free_bytes,
        "os_used_bytes": int(drive.used_bytes),

        "private_allocated_bytes": private_allocated,
        "private_used_bytes": private_used,

        "shared_allocated_bytes": shared_allocated,
        "shared_used_bytes": shared_used,

        "total_allocated_bytes": total_allocated,
        "total_homexa_used_bytes": total_homexa_used,
        "unused_reserved_bytes": unused_reserved,

        "safety_reserve_bytes": safety_reserve_bytes,
        "logical_available_bytes": logical_available,
        "physical_available_bytes": physical_available,
        "available_for_allocation_bytes": available_for_allocation,
    }


async def get_server_quota_summary(
    server_id: UUID,
    db: AsyncSession,
    safety_reserve_bytes: int = DEFAULT_SAFETY_RESERVE_BYTES,
) -> list[dict]:
    """Get quota summaries for all drives belonging to a server."""

    result = await db.execute(
        select(ServerDrive.id).where(
            ServerDrive.server_id == server_id
        )
    )

    drive_ids = list(result.scalars().all())

    summaries = []

    for drive_id in drive_ids:
        summaries.append(
            await get_drive_quota_summary(
                drive_id,
                db,
                safety_reserve_bytes,
            )
        )

    return summaries


async def validate_allocation(
    drive_id: UUID,
    requested_bytes: int,
    db: AsyncSession,
    safety_reserve_bytes: int = DEFAULT_SAFETY_RESERVE_BYTES,
) -> dict:
    """Validate whether a drive can accept an additional allocation."""

    if requested_bytes <= 0:
        raise ValueError("Requested allocation must be greater than zero.")

    summary = await get_drive_quota_summary(
        drive_id,
        db,
        safety_reserve_bytes,
    )

    if not summary["is_available"]:
        raise ValueError("Selected drive is unavailable.")

    available = summary["available_for_allocation_bytes"]

    if requested_bytes > available:
        raise ValueError(
            f"Insufficient storage. Available: {available} bytes; "
            f"requested: {requested_bytes} bytes."
        )

    return summary


async def get_member_quota(
    user_id: UUID,
    server_id: UUID,
    db: AsyncSession,
) -> MemberQuota | None:
    """Get a member's private quota for a server."""

    return await db.scalar(
        select(MemberQuota).where(
            MemberQuota.user_id == user_id,
            MemberQuota.server_id == server_id,
        )
    )


async def get_shared_quota(
    drive_id: UUID,
    db: AsyncSession,
) -> SharedQuota | None:
    """Get shared quota for a physical drive."""

    return await db.scalar(
        select(SharedQuota).where(
            SharedQuota.drive_id == drive_id
        )
    )
