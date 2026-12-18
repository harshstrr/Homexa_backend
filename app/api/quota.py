
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import db
from app.models.user import User
from app.models.quota_request import QuotaRequest
from app.api.auth import get_current_user, get_current_admin
from app.services import (
    allocation_service,
    quota_service,
    server_service,
)


router = APIRouter(prefix="/quotas", tags=["Storage Quotas"])


# -------------------------
# Request schemas
# -------------------------

class QuotaRequestCreate(BaseModel):
    requested_bytes: int = Field(gt=0)
    note: str | None = Field(default=None, max_length=500)


class QuotaRequestReview(BaseModel):
    approve: bool
    approved_bytes: int | None = Field(default=None, gt=0)
    drive_id: UUID | None = None
    note: str | None = Field(default=None, max_length=500)


class AllocationUpdate(BaseModel):
    allocated_bytes: int = Field(ge=0)
    note: str | None = Field(default=None, max_length=500)


# -------------------------
# Helpers
# -------------------------

def serialize_request(request: QuotaRequest) -> dict:
    return {
        "request_id": str(request.id),
        "server_id": str(request.server_id),
        "user_id": str(request.user_id),
        "requested_bytes": request.requested_bytes,
        "approved_bytes": request.approved_bytes,
        "approved_drive_id": (
            str(request.approved_drive_id)
            if request.approved_drive_id else None
        ),
        "status": request.status,
        "reviewed_by": (
            str(request.reviewed_by)
            if request.reviewed_by else None
        ),
        "note": request.note,
        "created_at": request.created_at,
        "updated_at": request.updated_at,
    }


async def require_server(database: AsyncSession):
    server = await server_service.get_server(database)

    if server is None:
        raise HTTPException(
            status_code=404,
            detail="Homexa server is not registered.",
        )

    return server


def service_error(exc: ValueError):
    message = str(exc)

    status_code = 404 if "not found" in message.lower() else 400

    raise HTTPException(
        status_code=status_code,
        detail=message,
    )


# -------------------------
# Member quota
# -------------------------

@router.get("/me")
async def get_my_quota(
    database: AsyncSession = Depends(db),
    current_user: User = Depends(get_current_user),
):
    server = await require_server(database)

    quota = await quota_service.get_member_quota(
        current_user.id,
        server.id,
        database,
    )

    if quota is None:
        return {
            "success": True,
            "message": "No private storage allocation found.",
            "data": None,
        }

    return {
        "success": True,
        "message": "Private quota fetched successfully.",
        "data": {
            "quota_id": str(quota.id),
            "server_id": str(quota.server_id),
            "drive_id": str(quota.drive_id),
            "allocated_bytes": quota.allocated_bytes,
            "used_bytes": quota.used_bytes,
            "available_bytes": max(
                quota.allocated_bytes - quota.used_bytes,
                0,
            ),
            "status": quota.status,
        },
    }


# -------------------------
# Request private quota
# -------------------------

@router.post("/requests")
async def create_quota_request(
    payload: QuotaRequestCreate,
    database: AsyncSession = Depends(db),
    current_user: User = Depends(get_current_user),
):
    server = await require_server(database)

    try:
        request = await allocation_service.request_member_quota(
            user_id=current_user.id,
            server_id=server.id,
            requested_bytes=payload.requested_bytes,
            db=database,
            note=payload.note,
        )
    except ValueError as exc:
        service_error(exc)

    return {
        "success": True,
        "message": "Storage request submitted successfully.",
        "data": serialize_request(request),
    }


# -------------------------
# List quota requests
# -------------------------

@router.get("/requests")
async def get_quota_requests(
    status: str | None = Query(
        default=None,
        pattern="^(pending|approved|rejected|cancelled)$",
    ),
    database: AsyncSession = Depends(db),
    current_user: User = Depends(get_current_user),
):
    server = await require_server(database)

    query = select(QuotaRequest).where(
        QuotaRequest.server_id == server.id
    )

    # Members can only see their own requests.
    if current_user.role != "ADMIN":
        query = query.where(
            QuotaRequest.user_id == current_user.id
        )

    if status:
        query = query.where(QuotaRequest.status == status)

    query = query.order_by(QuotaRequest.created_at.desc())

    result = await database.scalars(query)
    requests = result.all()

    return {
        "success": True,
        "message": "Quota requests fetched successfully.",
        "data": [
            serialize_request(request)
            for request in requests
        ],
    }


# -------------------------
# Cancel own pending request
# -------------------------

@router.patch("/requests/{request_id}/cancel")
async def cancel_quota_request(
    request_id: UUID,
    database: AsyncSession = Depends(db),
    current_user: User = Depends(get_current_user),
):
    try:
        request = await allocation_service.cancel_quota_request(
            request_id=request_id,
            user_id=current_user.id,
            db=database,
        )
    except ValueError as exc:
        service_error(exc)

    return {
        "success": True,
        "message": "Quota request cancelled successfully.",
        "data": serialize_request(request),
    }


# -------------------------
# Admin review request
# -------------------------

@router.patch("/requests/{request_id}/review")
async def review_quota_request(
    request_id: UUID,
    payload: QuotaRequestReview,
    database: AsyncSession = Depends(db),
    admin: User = Depends(get_current_admin),
):
    if payload.approve and (
        payload.approved_bytes is None or payload.drive_id is None
    ):
        raise HTTPException(
            status_code=422,
            detail="Approved storage and drive ID are required for approval.",
        )

    try:
        request = await allocation_service.review_quota_request(
            request_id=request_id,
            admin_user_id=admin.id,
            db=database,
            approve=payload.approve,
            approved_bytes=payload.approved_bytes,
            drive_id=payload.drive_id,
            note=payload.note,
        )
    except ValueError as exc:
        service_error(exc)

    return {
        "success": True,
        "message": (
            "Quota request approved successfully."
            if payload.approve
            else "Quota request rejected successfully."
        ),
        "data": serialize_request(request),
    }


# -------------------------
# Admin adjust allocation
# -------------------------

@router.patch("/allocations/{quota_id}")
async def update_member_allocation(
    quota_id: UUID,
    payload: AllocationUpdate,
    database: AsyncSession = Depends(db),
    admin: User = Depends(get_current_admin),
):
    try:
        quota = await allocation_service.adjust_member_allocation(
            quota_id=quota_id,
            admin_user_id=admin.id,
            new_allocated_bytes=payload.allocated_bytes,
            db=database,
            note=payload.note,
        )
    except ValueError as exc:
        service_error(exc)

    return {
        "success": True,
        "message": "Member allocation updated successfully.",
        "data": {
            "quota_id": str(quota.id),
            "user_id": str(quota.user_id),
            "drive_id": str(quota.drive_id),
            "allocated_bytes": quota.allocated_bytes,
            "used_bytes": quota.used_bytes,
            "available_bytes": max(
                quota.allocated_bytes - quota.used_bytes,
                0,
            ),
            "status": quota.status,
        },
    }


# -------------------------
# Storage summaries
# -------------------------

@router.get("/storage")
async def get_storage_summary(
    database: AsyncSession = Depends(db),
    current_user: User = Depends(get_current_user),
):
    server = await require_server(database)

    summaries = await quota_service.get_server_quota_summary(
        server.id,
        database,
    )

    return {
        "success": True,
        "message": "Storage summaries fetched successfully.",
        "data": summaries,
    }


@router.get("/storage/drives/{drive_id}")
async def get_drive_storage_summary(
    drive_id: UUID,
    database: AsyncSession = Depends(db),
    current_user: User = Depends(get_current_user),
):
    server = await require_server(database)

    try:
        summary = await quota_service.get_drive_quota_summary(
            drive_id,
            database,
        )
    except ValueError as exc:
        service_error(exc)

    if summary["drive_id"] is None:
        raise HTTPException(
            status_code=404,
            detail="Drive not found.",
        )

    # Prevent querying another server's drive.
    from app.models.server_drive import ServerDrive

    drive = await database.get(ServerDrive, drive_id)

    if drive is None or drive.server_id != server.id:
        raise HTTPException(
            status_code=404,
            detail="Drive not found.",
        )

    return {
        "success": True,
        "message": "Drive storage summary fetched successfully.",
        "data": summary,
    }
