
from pathlib import Path
from urllib.parse import quote
from uuid import UUID
import mimetypes

import aiofiles

from fastapi import HTTPException
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.file import File
from app.models.server_drive import ServerDrive
from app.models.member_quota import MemberQuota
from app.models.shared_quota import SharedQuota
from app.models.user import User

DOWNLOAD_CHUNK_SIZE = 1024 * 1024  



async def _get_authorized_file(
    file_id: UUID,
    server_id: UUID,
    user_id: UUID,
    db: AsyncSession,
    shared_quota_id: UUID | None = None,
) -> tuple[File, ServerDrive, UUID | None]:
    """Verify file access and return the file and drive."""

    file = await db.scalar(
        select(File).where(
            File.id == file_id,
            File.server_id == server_id,
            File.is_deleted.is_(False),
            File.is_directory.is_(False),
        )
    )

    if file is None:
        raise HTTPException(
            status_code=404,
            detail="File not found.",
        )

    allocation_id = None

    if file.scope == "private":

        quota = await db.scalar(
            select(MemberQuota).where(
                MemberQuota.id == file.member_quota_id,
                MemberQuota.server_id == server_id,
                MemberQuota.user_id == user_id,
                MemberQuota.drive_id == file.drive_id,
                MemberQuota.status == "active",
            )
        )

        if quota is None:
            raise HTTPException(
                status_code=403,
                detail="Access denied.",
            )

        allocation_id = quota.id

    elif file.scope == "shared":
        if shared_quota_id is not None and file.shared_quota_id != shared_quota_id:
            raise HTTPException(
                status_code=403,
                detail="Access denied.",
            )

        quota = await db.scalar(
            select(SharedQuota).where(
                SharedQuota.id == file.shared_quota_id,
                SharedQuota.server_id == server_id,
                SharedQuota.drive_id == file.drive_id,
            )
        )

        if quota is None:
            raise HTTPException(
                status_code=403,
                detail="Access denied.",
            )

        allocation_id = quota.id

    else:
        raise HTTPException(
            status_code=400,
            detail="Invalid file scope.",
        )

    drive = await db.scalar(
        select(ServerDrive).where(
            ServerDrive.id == file.drive_id,
            ServerDrive.server_id == server_id,
            ServerDrive.is_available.is_(True),
        )
    )

    if drive is None:
        raise HTTPException(
            status_code=503,
            detail="The storage drive is unavailable.",
        )

    return file, drive, allocation_id


def _resolve_file_path(
    drive: ServerDrive,
    user: User,
    scope: str,
    relative_path: str,
) -> Path:
    """Resolve a stored relative path without allowing traversal."""

    root = (
        Path(drive.mount_path)
        / "HomexaData"
        / str(user.name)
        / scope
    ).resolve()

    target = (root / relative_path).resolve()

    try:
        target.relative_to(root)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid storage path.")

    return target


async def download_file(
    file_id: UUID,
    server_id: UUID,
    user: User,
    db: AsyncSession,
    shared_quota_id: UUID | None = None,
) -> StreamingResponse:
    """Return a memory-efficient download response."""

    file, drive, allocation_id = await _get_authorized_file(
        file_id,
        server_id,
        user.id,
        db,
        shared_quota_id,
    )

    path = _resolve_file_path(
        drive,
        user,
        file.scope,
        file.storage_path,
    )

    if not path.exists() or not path.is_file():
        raise HTTPException(status_code=404, detail="Physical file not found.")

    async def file_iterator():
        async with aiofiles.open(path, "rb") as source:
            while True:
                chunk = await source.read(DOWNLOAD_CHUNK_SIZE)

                if not chunk:
                    break

                yield chunk

    filename = quote(file.original_name or file.name, safe="")
    media_type = (
        file.mime_type
        or mimetypes.guess_type(file.original_name or file.name)[0]
        or "application/octet-stream"
    )

    headers = {
        "Content-Disposition": (
            f"attachment; filename*=UTF-8''{filename}"
        ),
        "Content-Length": str(path.stat().st_size),
        "Cache-Control": "private, no-store",
        "X-Content-Type-Options": "nosniff",
    }

    return StreamingResponse(
        file_iterator(),
        media_type=media_type,
        headers=headers,
    )

