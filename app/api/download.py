
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import db
from app.models.user import User
from app.api.auth import get_current_user
from app.services import server_service, download_service


router = APIRouter(prefix="/downloads", tags=["File Downloads"])


@router.get("/{file_id}")
async def download_file(
    file_id: UUID,
    shared_quota_id: UUID | None = Query(default=None),
    database: AsyncSession = Depends(db),
    current_user: User = Depends(get_current_user),
):
    server = await server_service.get_server(database)

    if server is None or not server.is_active:
        raise HTTPException(
            status_code=503,
            detail="Homexa server is unavailable.",
        )

    return await download_service.download_file(
        file_id=file_id,
        server_id=server.id,
        user=current_user,
        db=database,
        shared_quota_id=shared_quota_id,
    )

