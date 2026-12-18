import os
from pathlib import Path
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.file import File
from app.models.member_quota import MemberQuota
from datetime import datetime, timezone
import os
from pathlib import Path
from app.services.upload_service import _storage_root, _safe_path
from app.models import ServerDrive
from app.models.user import User

def _validate_scope(scope: str) -> None:
    if scope not in ("private", "shared"):
        raise ValueError("Scope must be 'private' or 'shared'.")


async def _get_scope_quota(
    server_id: UUID,
    user_id: UUID,
    scope: str,
    db: AsyncSession,
    shared_quota_id: UUID | None = None,
):
    """Resolve the storage allocation for the requested scope."""

    _validate_scope(scope)

    if scope == "private":
        quota = await db.scalar(
            select(MemberQuota).where(
                MemberQuota.server_id == server_id,
                MemberQuota.user_id == user_id,
                MemberQuota.status == "active",
            )
        )

        if quota is None:
            raise ValueError("You do not have an active private allocation.")

        return quota, None

    if shared_quota_id is None:
        raise ValueError("A validated shared storage allocation is required.")

    from app.models.shared_quota import SharedQuota

    shared = await db.scalar(
        select(SharedQuota).where(
            SharedQuota.id == shared_quota_id,
            SharedQuota.server_id == server_id,
        )
    )

    if shared is None:
        raise ValueError("Shared storage allocation not found.")

    return None, shared



def _matches_file_filter(file: File, file_type: str) -> bool:
    if file_type == "all":
        return True

    if file_type == "folders":
        return file.is_directory

    if file.is_directory:
        return False

    mime = (file.mime_type or "").lower()
    extension = (file.extension or "").lower().lstrip(".")

    categories = {
        "images": {
            "mime": ("image/",),
            "extensions": {
                "jpg", "jpeg", "png", "gif", "webp",
                "bmp", "tiff", "tif", "heic", "heif", "avif",
            },
        },
        "videos": {
            "mime": ("video/",),
            "extensions": {
                "mp4", "mkv", "mov", "avi", "webm",
                "m4v", "3gp", "mpeg", "mpg", "ts",
            },
        },
        "audio": {
            "mime": ("audio/",),
            "extensions": {
                "mp3", "wav", "aac", "flac", "ogg",
                "m4a", "wma", "opus", "aiff",
            },
        },
        "documents": {
            "mime": (
                "text/",
                "application/pdf",
                "application/msword",
                "application/rtf",
                "application/vnd.openxmlformats-officedocument",
                "application/vnd.oasis.opendocument",
            ),
            "extensions": {
                "pdf", "doc", "docx", "xls", "xlsx",
                "ppt", "pptx", "txt", "rtf", "csv",
                "odt", "ods", "odp",
            },
        },
    }

    category = categories.get(file_type)

    if category is None:
        raise ValueError(
            "Invalid file filter. Use all, images, videos, audio, documents, or folders."
        )

    return (
        any(mime.startswith(prefix) for prefix in category["mime"])
        or extension in category["extensions"]
    )


async def list_files(
    server_id: UUID,
    user_id: UUID,
    scope: str,
    db: AsyncSession,
    parent_id: UUID | None = None,
    shared_quota_id: UUID | None = None,
    include_deleted: bool = False,
    file_type: str = "all",
) -> list[File]:
    """List files and folders inside a storage scope."""

    allowed_filters = {
        "all",
        "images",
        "videos",
        "audio",
        "documents",
        "folders",
    }

    file_type = file_type.lower().strip()

    if file_type not in allowed_filters:
        raise ValueError("Invalid file filter.")

    member_quota, shared_quota = await _get_scope_quota(
        server_id,
        user_id,
        scope,
        db,
        shared_quota_id,
    )

    query = select(File).where(
        File.server_id == server_id,
        File.scope == scope,
    )

    if member_quota is not None:
        query = query.where(
            File.member_quota_id == member_quota.id
        )
    else:
        query = query.where(
            File.shared_quota_id == shared_quota.id
        )

    if not include_deleted:
        query = query.where(
            File.is_deleted.is_(False)
        )

    # ALL preserves the original behavior:
    # only direct children of the selected folder.
    if file_type == "all":
        query = query.where(
            File.parent_id == parent_id
        )

        query = query.order_by(
            File.is_directory.desc(),
            File.name.asc(),
        )

        result = await db.execute(query)
        return list(result.scalars().all())

    # FOLDERS also shows only direct child folders.
    if file_type == "folders":
        query = query.where(
            File.parent_id == parent_id,
            File.is_directory.is_(True),
        )

        query = query.order_by(File.name.asc())

        result = await db.execute(query)
        return list(result.scalars().all())

    # Media/document filters search recursively inside
    # the selected folder, including nested folders.
    result = await db.execute(query)

    all_files = list(result.scalars().all())

    children_by_parent: dict[UUID | None, list[File]] = {}

    for item in all_files:
        children_by_parent.setdefault(
            item.parent_id,
            [],
        ).append(item)

    matching_files: list[File] = []
    pending = list(children_by_parent.get(parent_id, []))

    while pending:
        current = pending.pop()

        if current.is_directory:
            pending.extend(
                children_by_parent.get(current.id, [])
            )
            continue

        if _matches_file_filter(current, file_type):
            matching_files.append(current)

    matching_files.sort(
        key=lambda item: item.name.lower()
    )

    return matching_files




async def get_file(
    file_id: UUID,
    server_id: UUID,
    user_id: UUID,
    db: AsyncSession,
    shared_quota_id: UUID | None = None,
    include_deleted: bool = False,
) -> File | None:

    file = await db.scalar(
        select(File).where(
            File.id == file_id,
            File.server_id == server_id,
        )
    )

    if file is None:
        return None

    if file.is_deleted and not include_deleted:
        return None

    if file.scope == "private":

        quota = await db.scalar(
            select(MemberQuota).where(
                MemberQuota.id == file.member_quota_id,
                MemberQuota.server_id == server_id,
                MemberQuota.user_id == user_id,
            )
        )

        if quota is None:
            return None

    elif file.scope == "shared":

        if shared_quota_id is None:
            return None

        if file.shared_quota_id != shared_quota_id:
            return None

    else:
        return None

    return file



async def rename_file(
    file_id: UUID,
    server_id: UUID,
    user_id: UUID,
    new_name: str,
    db: AsyncSession,
    shared_quota_id: UUID | None = None,
) -> File:
    """Rename a file or folder without changing its physical path."""

    new_name = new_name.strip()

    if not new_name:
        raise ValueError("File name cannot be empty.")

    if new_name in (".", "..") or any(
        char in new_name for char in ('/', '\\', '\0')
    ):
        raise ValueError("Invalid file name.")

    file = await get_file(
        file_id,
        server_id,
        user_id,
        db,
        shared_quota_id,
    )

    if file is None:
        raise ValueError("File not found or access denied.")

    if file.name == new_name:
        return file

    # Prevent duplicate names in the same folder and storage scope.
    query = select(File.id).where(
        File.server_id == server_id,
        File.scope == file.scope,
        File.parent_id == file.parent_id,
        File.name == new_name,
        File.is_deleted.is_(False),
        File.id != file.id,
    )

    if file.member_quota_id is not None:
        query = query.where(
            File.member_quota_id == file.member_quota_id
        )

    if file.shared_quota_id is not None:
        query = query.where(
            File.shared_quota_id == file.shared_quota_id
        )

    duplicate = await db.scalar(query.limit(1))

    if duplicate is not None:
        raise ValueError("A file with this name already exists.")

    file.name = new_name

    try:
        await db.commit()
        await db.refresh(file)
    except Exception:
        await db.rollback()
        raise

    return file


async def delete_file(
    file_id: UUID,
    server_id: UUID,
    user: User,
    db: AsyncSession,
    shared_quota_id: UUID | None = None,
) -> File:
    """Move a file or folder into the recycle bin."""

    file = await get_file(
        file_id,
        server_id,
        user.id,
        db,
        shared_quota_id,
    )

    if file is None:
        raise ValueError("File not found or access denied.")

    if file.is_deleted:
        raise ValueError("File is already deleted.")

    drive = await db.get(ServerDrive, file.drive_id)

    if drive is None or not drive.is_available:
        raise ValueError("Storage drive is unavailable.")

    # Resolve the original storage location.
    # This root is for private storage.
    # Use your shared-storage root resolver for shared files.
    if file.scope != "private":
        raise ValueError(
            "Shared storage root must be resolved separately."
        )

    root = _storage_root(drive, user.name)

    source_path = _safe_path(
        root,
        file.storage_path,
    )

    if not source_path.exists():
        raise ValueError("Physical file or folder does not exist.")

    # Recycle bin stays on the same physical drive.
    recycle_dir = root / ".recycle_bin"
    recycle_dir.mkdir(parents=True, exist_ok=True)

    # Unique name prevents collisions.
    recycle_name = (
        f"{file.id}_{source_path.name}"
    )

    recycle_path = recycle_dir / recycle_name

    if recycle_path.exists():
        raise ValueError("Recycle bin destination already exists.")

    moved = False

    try:
        # Atomic move on the same filesystem.
        os.replace(source_path, recycle_path)
        moved = True

        file.is_deleted = True
        file.deleted_at = datetime.now(timezone.utc)

        await db.commit()
        await db.refresh(file)

        return file

    except Exception:
        await db.rollback()

        # Restore original physical location if DB fails.
        if moved and recycle_path.exists():
            source_path.parent.mkdir(
                parents=True,
                exist_ok=True,
            )
            os.replace(recycle_path, source_path)

        raise





async def restore_file(
    file_id: UUID,
    server_id: UUID,
    user_id: UUID,
    db: AsyncSession,
    shared_quota_id: UUID | None = None,
) -> File:
    """Restore a soft-deleted file or folder from recycle bin."""

    file = await get_file(
        file_id,
        server_id,
        user_id,
        db,
        shared_quota_id,
        include_deleted=True,
    )

    if file is None:
        raise ValueError("File not found or access denied.")

    if not file.is_deleted:
        raise ValueError("File is not in recycle bin.")

    drive = await db.get(ServerDrive, file.drive_id)

    if drive is None or not drive.is_available:
        raise ValueError("Storage drive is unavailable.")

    # Resolve the same storage root used during upload/delete.
    if file.scope != "private":
        raise ValueError(
            "Shared storage restoration requires its own root resolver."
        )

    owner = await db.get(User, file.owner_user_id)

    if owner is None:
        raise ValueError("File owner not found.")

    root = _storage_root(drive, owner.name)

    # Original physical location.
    original_path = _safe_path(
        root,
        file.storage_path,
    )

    # Recycle bin location.
    recycle_dir = root / ".recycle_bin"

    recycle_name = (
        f"{file.id}_{Path(file.storage_path).name}"
    )

    recycle_path = _safe_path(
        root,
        f".recycle_bin/{recycle_name}",
    )

    if not recycle_path.exists():
        raise ValueError("File not found in recycle bin.")

    # Prevent overwriting existing files/folders.
    if original_path.exists():
        raise ValueError(
            "Original storage location is already occupied."
        )

    # Check for an active file with the same name.
    duplicate = await db.scalar(
        select(File.id).where(
            File.server_id == server_id,
            File.member_quota_id == file.member_quota_id,
            File.parent_id == file.parent_id,
            File.name == file.name,
            File.is_deleted.is_(False),
            File.id != file.id,
        ).limit(1)
    )

    if duplicate is not None:
        raise ValueError(
            "A file with this name already exists."
        )

    moved = False

    try:
        # Recreate original parent directory if necessary.
        original_path.parent.mkdir(
            parents=True,
            exist_ok=True,
        )

        # Move physical file/folder back.
        os.replace(
            recycle_path,
            original_path,
        )

        moved = True

        file.is_deleted = False
        file.deleted_at = None

        await db.commit()
        await db.refresh(file)

        return file

    except Exception:
        await db.rollback()

        # Move it back into recycle bin if DB operation fails.
        if moved and original_path.exists():
            recycle_dir.mkdir(
                parents=True,
                exist_ok=True,
            )

            os.replace(
                original_path,
                recycle_path,
            )

        raise
