
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import db
from app.models.user import User
from app.api.auth import get_current_user
from app.services import file_service, server_service


router = APIRouter(prefix="/files", tags=["Files"])


# -------------------------
# Request schemas
# -------------------------

class RenameFileRequest(BaseModel):
    name: str = Field(min_length=1, max_length=255)


# -------------------------
# Helpers
# -------------------------

async def require_server(database: AsyncSession):
    server = await server_service.get_server(database)

    if server is None:
        raise HTTPException(
            status_code=404,
            detail="Homexa server is not registered.",
        )

    return server


def ensure_private_scope(scope: str):
    if scope != "private":
        raise HTTPException(
            status_code=403,
            detail=(
                "Shared storage access is not enabled until "
                "family membership authorization is implemented."
            ),
        )


def serialize_file(file) -> dict:
    return {
        "file_id": str(file.id),
        "server_id": str(file.server_id),
        "drive_id": str(file.drive_id),
        "parent_id": str(file.parent_id) if file.parent_id else None,
        "name": file.name,
        "original_name": file.original_name,
        "mime_type": file.mime_type,
        "extension": file.extension,
        "size_bytes": file.size_bytes,
        "scope": file.scope,
        "is_directory": file.is_directory,
        "is_deleted": file.is_deleted,
        "deleted_at": file.deleted_at,
        "created_at": file.created_at,
        "updated_at": file.updated_at,
    }


def service_error(exc: ValueError):
    message = str(exc)

    status_code = 404 if (
        "not found" in message.lower()
        or "access denied" in message.lower()
    ) else 400

    raise HTTPException(
        status_code=status_code,
        detail=message,
    )


# -------------------------
# List files and folders
# -------------------------


@router.get("/")
async def get_files(
    scope: str = Query(default="private"),
    parent_id: UUID | None = Query(default=None),
    include_deleted: bool = False,
    file_type: str = Query(default="all"),
    database: AsyncSession = Depends(db),
    current_user: User = Depends(get_current_user),
):
    ensure_private_scope(scope)

    server = await require_server(database)

    try:
        files = await file_service.list_files(
            server_id=server.id,
            user_id=current_user.id,
            scope=scope,
            db=database,
            parent_id=parent_id,
            include_deleted=include_deleted,
            file_type=file_type,
        )
    except ValueError as exc:
        service_error(exc)

    return {
        "success": True,
        "message": "Files fetched successfully.",
        "data": [
            serialize_file(file)
            for file in files
        ],
    }

# -------------------------
# Get file metadata
# -------------------------

@router.get("/{file_id}")
async def get_file(
    file_id: UUID,
    scope: str = Query(default="private"),
    include_deleted: bool = False,
    database: AsyncSession = Depends(db),
    current_user: User = Depends(get_current_user),
):
    ensure_private_scope(scope)

    server = await require_server(database)

    file = await file_service.get_file(
        file_id=file_id,
        server_id=server.id,
        user_id=current_user.id,
        db=database,
        include_deleted=include_deleted,
    )

    if file is None or file.scope != "private":
        raise HTTPException(
            status_code=404,
            detail="File not found.",
        )

    return {
        "success": True,
        "message": "File fetched successfully.",
        "data": serialize_file(file),
    }


# -------------------------
# Rename file or folder
# -------------------------

@router.patch("/{file_id}/rename")
async def rename_file(
    file_id: UUID,
    payload: RenameFileRequest,
    scope: str = Query(default="private"),
    database: AsyncSession = Depends(db),
    current_user: User = Depends(get_current_user),
):
    ensure_private_scope(scope)

    server = await require_server(database)

    try:
        file = await file_service.rename_file(
            file_id=file_id,
            server_id=server.id,
            user_id=current_user.id,
            new_name=payload.name,
            db=database,
        )
    except ValueError as exc:
        service_error(exc)

    return {
        "success": True,
        "message": "File renamed successfully.",
        "data": serialize_file(file),
    }


# -------------------------
# Delete file or folder
# -------------------------

@router.delete("/{file_id}")
async def delete_file(
    file_id: UUID,
    scope: str = Query(default="private"),
    database: AsyncSession = Depends(db),
    current_user: User = Depends(get_current_user),
):
    ensure_private_scope(scope)

    server = await require_server(database)

    try:
        file = await file_service.delete_file(
            file_id=file_id,
            server_id=server.id,
            user=current_user,
            db=database,
        )
    except ValueError as exc:
        service_error(exc)

    return {
        "success": True,
        "message": "File moved to recycle bin.",
        "data": serialize_file(file),
    }


# -------------------------
# Restore deleted file
# -------------------------

@router.post("/{file_id}/restore")
async def restore_file(
    file_id: UUID,
    scope: str = Query(default="private"),
    database: AsyncSession = Depends(db),
    current_user: User = Depends(get_current_user),
):
    ensure_private_scope(scope)

    server = await require_server(database)

    try:
        file = await file_service.restore_file(
            file_id=file_id,
            server_id=server.id,
            user_id=current_user.id,
            db=database,
        )
    except ValueError as exc:
        service_error(exc)

    return {
        "success": True,
        "message": "File restored successfully.",
        "data": serialize_file(file),
    }
