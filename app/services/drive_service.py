
import os
import ctypes
from datetime import datetime, timezone
from pathlib import Path
from uuid import UUID

import psutil

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.server import Server
from app.models.server_drive import ServerDrive


def _get_volume_id(mount_path: str) -> str | None:
    """Get the Windows volume serial number."""

    if os.name != "nt":
        return None

    root = os.path.abspath(mount_path)

    if not root.endswith("\\"):
        root += "\\"

    serial_number = ctypes.c_ulong()

    try:
        success = ctypes.windll.kernel32.GetVolumeInformationW(
            ctypes.c_wchar_p(root),
            None,
            0,
            ctypes.byref(serial_number),
            None,
            None,
            None,
            0,
        )

        if success:
            return f"{serial_number.value:08X}"

    except (AttributeError, OSError):
        pass

    return None


def scan_local_drives() -> list[dict]:
    """
    Detect mounted storage volumes and read their capacity.

    Returns drive information without modifying the database.
    """

    drives = []
    seen_mounts = set()

    for partition in psutil.disk_partitions(all=False):
        mount_path = partition.mountpoint

        if not mount_path:
            continue

        normalized_path = os.path.normcase(
            os.path.abspath(mount_path)
        )

        if normalized_path in seen_mounts:
            continue

        seen_mounts.add(normalized_path)

        # Skip optical drives.
        if "cdrom" in partition.opts.lower():
            continue

        try:
            usage = psutil.disk_usage(mount_path)
        except (PermissionError, OSError):
            continue

        total_bytes = int(usage.total)
        free_bytes = int(usage.free)
        used_bytes = total_bytes - free_bytes

        if total_bytes <= 0:
            continue

        name = Path(mount_path).drive or mount_path

        drives.append({
            "name": name,
            "mount_path": mount_path,
            "volume_id": _get_volume_id(mount_path),
            "filesystem": partition.fstype or None,
            "total_bytes": total_bytes,
            "free_bytes": free_bytes,
            "used_bytes": used_bytes,
        })

    return drives


async def get_server_drives(
    server_id: UUID,
    db: AsyncSession,
    available_only: bool = False,
) -> list[ServerDrive]:
    """Get registered drives belonging to a server."""

    query = select(ServerDrive).where(
        ServerDrive.server_id == server_id
    )

    if available_only:
        query = query.where(
            ServerDrive.is_available.is_(True)
        )

    query = query.order_by(ServerDrive.mount_path.asc())

    result = await db.execute(query)

    return list(result.scalars().all())


async def get_drive_by_id(
    drive_id: UUID,
    db: AsyncSession,
) -> ServerDrive | None:
    """Get a registered drive by ID."""

    return await db.get(ServerDrive, drive_id)


async def sync_server_drives(
    server_id: UUID,
    db: AsyncSession,
) -> list[ServerDrive]:
    """
    Scan local volumes and synchronize them with the database.

    Missing volumes are marked unavailable, not deleted.
    """

    server = await db.get(Server, server_id)

    if server is None:
        raise ValueError("Server not found.")

    detected_drives = scan_local_drives()

    existing_drives = await get_server_drives(
        server_id,
        db,
    )

    existing_by_mount = {
        os.path.normcase(os.path.abspath(drive.mount_path)): drive
        for drive in existing_drives
    }

    detected_mounts = set()
    scanned_at = datetime.now(timezone.utc)

    try:
        for detected in detected_drives:
            mount_key = os.path.normcase(
                os.path.abspath(detected["mount_path"])
            )

            detected_mounts.add(mount_key)

            drive = existing_by_mount.get(mount_key)

            if drive is None:
                drive = ServerDrive(
                    server_id=server_id,
                    **detected,
                    is_available=True,
                    last_scanned_at=scanned_at,
                )

                db.add(drive)

            else:
                for field, value in detected.items():
                    setattr(drive, field, value)

                drive.is_available = True
                drive.last_scanned_at = scanned_at

        # Keep historical records for disconnected drives.
        for drive in existing_drives:
            mount_key = os.path.normcase(
                os.path.abspath(drive.mount_path)
            )

            if mount_key not in detected_mounts:
                drive.is_available = False

        await db.commit()

    except Exception:
        await db.rollback()
        raise

    return await get_server_drives(
        server_id,
        db,
    )


async def get_drive_stats(
    drive_id: UUID,
    db: AsyncSession,
) -> dict | None:
    """Get physical volume statistics."""

    drive = await get_drive_by_id(drive_id, db)

    if drive is None:
        return None

    return {
        "drive_id": drive.id,
        "server_id": drive.server_id,
        "name": drive.name,
        "mount_path": drive.mount_path,
        "filesystem": drive.filesystem,
        "total_bytes": drive.total_bytes,
        "free_bytes": drive.free_bytes,
        "used_bytes": drive.used_bytes,
        "is_available": drive.is_available,
        "last_scanned_at": drive.last_scanned_at,
    }
