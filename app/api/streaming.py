
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import db
from app.models.user import User
from app.api.auth import get_current_user
from app.services import server_service, streaming_service


router = APIRouter(prefix="/stream", tags=["Media Streaming"])


@router.get("/{file_id}")
async def stream_file(
    file_id: UUID,
    range_header: str | None = Header(
        default=None,
        alias="Range",
    ),
    database: AsyncSession = Depends(db),
    current_user: User = Depends(get_current_user),
):
    server = await server_service.get_server(database)

    if server is None or not server.is_active:
        raise HTTPException(
            status_code=503,
            detail="Homexa server is unavailable.",
        )

    # Shared files remain inaccessible until family membership
    # authorization is implemented.
    return await streaming_service.stream_video(
        file_id=file_id,
        server_id=server.id,
        user=current_user,
        db=database,
        range_header=range_header,
    )
