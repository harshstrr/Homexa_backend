
from uuid import UUID

from fastapi import (
    APIRouter,
    Depends,
    File as FastAPIFile,
    UploadFile,
    status,
)
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.auth import get_current_user
from app.core.database import db
from app.models.user import User

from app.services.schema.upload import (
    UploadInitRequest,
    UploadInitResponse,
    UploadStatusResponse,
)

from app.services import (
    upload_service,
    external_download_service,
)


router = APIRouter(
    prefix="/uploads",
    tags=["Uploads"],
)



@router.post(
    "/external",
    status_code=status.HTTP_202_ACCEPTED,
)
async def external_file_api(
    payload: upload_service.External_media_download,
    db: AsyncSession = Depends(db),
    user: User = Depends(get_current_user),
):

    return await external_download_service.create_external_download(
        db=db,
        user=user,
        request=payload,
    )


@router.get("/external")
async def list_external_downloads_api(
    db: AsyncSession = Depends(db),
    user: User = Depends(get_current_user),
):
    """
    List all external downloads belonging to the current user.
    """

    return await external_download_service.list_external_downloads(
        db=db,
        user=user,
    )


@router.get("/external/{download_id}")
async def get_external_download_api(
    download_id: UUID,
    db: AsyncSession = Depends(db),
    user: User = Depends(get_current_user),
):
    """
    Get the status and progress of one external download.
    """

    return await external_download_service.get_external_download(
        db=db,
        user=user,
        job_id=download_id,
    )


@router.delete(
    "/external/{download_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def cancel_external_download_api(
    download_id: UUID,
    db: AsyncSession = Depends(db),
    user: User = Depends(get_current_user),
):
    """
    Cancel a queued external download.
    """

    await external_download_service.cancel_external_download(
        db=db,
        user=user,
        job_id=download_id,
    )

    return None


# ==========================================================
# CHUNKED UPLOADS - EXISTING IMPLEMENTATION
# ==========================================================

@router.post(
    "/init",
    response_model=UploadInitResponse,
    status_code=status.HTTP_201_CREATED,
)
async def initialize_upload(
    payload: UploadInitRequest,
    db: AsyncSession = Depends(db),
    user: User = Depends(get_current_user),
):
    return await upload_service.initialize_upload(
        db=db,
        user=user,
        request=payload,
    )


@router.put("/{upload_id}/chunks/{chunk_index}")
async def upload_chunk(
    upload_id: UUID,
    chunk_index: int,
    chunk: UploadFile = FastAPIFile(...),
    db: AsyncSession = Depends(db),
    user: User = Depends(get_current_user),
):
    return await upload_service.upload_chunk(
        db=db,
        user=user,
        upload_id=upload_id,
        chunk_index=chunk_index,
        upload=chunk,
    )

@router.get(
    "/{upload_id}/status",
    response_model=UploadStatusResponse,
)
async def get_upload_status(
    upload_id: UUID,
    db: AsyncSession = Depends(db),
    user: User = Depends(get_current_user),
):
    return await upload_service.get_upload_status(
        db=db,
        user=user,
        upload_id=upload_id,
    )


@router.post("/{upload_id}/complete")
async def complete_upload(
    upload_id: UUID,
    db: AsyncSession = Depends(db),
    user: User = Depends(get_current_user),
):
    return await upload_service.complete_upload(
        db=db,
        user=user,
        upload_id=upload_id,
    )


@router.delete(
    "/{upload_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def cancel_upload(
    upload_id: UUID,
    db: AsyncSession = Depends(db),
    user: User = Depends(get_current_user),
):
    await upload_service.cancel_upload(
        db=db,
        user=user,
        upload_id=upload_id,
    )

    return None
