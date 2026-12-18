
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import db
from app.models.user import User
from app.api.auth import get_current_user, get_current_admin
from app.services import drive_service, server_service


router = APIRouter(prefix="/drives", tags=["Storage Drives"])


def serialize_drive(drive):
    return {
        "drive_id": str(drive.id),
        "server_id": str(drive.server_id),
        "name": drive.name,
        "mount_path": drive.mount_path,
        "volume_id": drive.volume_id,
        "filesystem": drive.filesystem,
        "total_bytes": drive.total_bytes,
        "free_bytes": drive.free_bytes,
        "used_bytes": drive.used_bytes,
        "is_available": drive.is_available,
        "last_scanned_at": drive.last_scanned_at,
    }


# -------------------------
# List registered drives
# -------------------------

@router.get("/")
async def get_drives(
    available_only: bool = False,
    database: AsyncSession = Depends(db),
    current_user: User = Depends(get_current_user),
):
    server = await server_service.get_server(database)

    if not server:
        raise HTTPException(
            status_code=404,
            detail="Homexa server not registered.",
        )

    drives = await drive_service.get_server_drives(
        server.id,
        database,
        available_only=available_only,
    )

    return {
        "success": True,
        "message": "Drives fetched successfully.",
        "data": [
            serialize_drive(drive)
            for drive in drives
        ],
    }


# -------------------------
# Synchronize physical drives
# -------------------------

@router.post("/sync")
async def sync_drives(
    database: AsyncSession = Depends(db),
    admin: User = Depends(get_current_admin),
):
    server = await server_service.get_server(database)

    if not server:
        raise HTTPException(
            status_code=404,
            detail="Homexa server not registered.",
        )

    # Scans local Windows drives and synchronizes database records.
    drives = await drive_service.sync_server_drives(
        server.id,
        database,
    )

    return {
        "success": True,
        "message": "Drive synchronization completed.",
        "data": [
            serialize_drive(drive)
            for drive in drives
        ],
    }


# -------------------------
# Get individual drive
# -------------------------

@router.get("/{drive_id}")
async def get_drive(
    drive_id: UUID,
    database: AsyncSession = Depends(db),
    current_user: User = Depends(get_current_user),
):
    drive = await drive_service.get_drive_by_id(
        drive_id,
        database,
    )

    if not drive:
        raise HTTPException(
            status_code=404,
            detail="Drive not found.",
        )

    return {
        "success": True,
        "message": "Drive fetched successfully.",
        "data": serialize_drive(drive),
    }


# -------------------------
# Get individual drive statistics
# -------------------------

@router.get("/{drive_id}/stats")
async def get_drive_stats(
    drive_id: UUID,
    database: AsyncSession = Depends(db),
    current_user: User = Depends(get_current_user),
):
    drive = await drive_service.get_drive_by_id(
        drive_id,
        database,
    )

    if not drive:
        raise HTTPException(
            status_code=404,
            detail="Drive not found.",
        )

    stats = await drive_service.get_drive_stats(
        drive_id,
        database,
    )

    return {
        "success": True,
        "message": "Drive statistics fetched successfully.",
        "data": stats,
    }


