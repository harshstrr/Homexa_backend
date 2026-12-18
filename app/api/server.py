
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import db
from app.models.user import User
from app.api.auth import get_current_user, get_current_admin
from app.services import server_service


router = APIRouter(prefix="/server", tags=["Server"])


# -------------------------
# Request schemas
# -------------------------

class ServerCreateRequest(BaseModel):
    name: str = Field(
        default="Homexa Home Server",
        min_length=1,
        max_length=120,
    )
    hostname: str | None = Field(default=None, max_length=255)
    operating_system: str | None = Field(default=None, max_length=100)
    agent_version: str | None = Field(default=None, max_length=50)


class ServerUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    hostname: str | None = Field(default=None, max_length=255)
    operating_system: str | None = Field(default=None, max_length=100)
    agent_version: str | None = Field(default=None, max_length=50)
    is_active: bool | None = None


# -------------------------
# Create server
# -------------------------

@router.post("/")
async def create_server(
    payload: ServerCreateRequest,
    database: AsyncSession = Depends(db),
    admin: User = Depends(get_current_admin),
):
    existing = await server_service.get_server(database)

    if existing:
        raise HTTPException(
            status_code=409,
            detail="A Homexa server is already registered.",
        )

    server = await server_service.create_server(
        database,
        name=payload.name,
        hostname=payload.hostname,
        operating_system=payload.operating_system,
        agent_version=payload.agent_version,
    )

    return {
        "success": True,
        "message": "Homexa server registered successfully.",
        "data": {
            "server_id": str(server.id),
            "name": server.name,
            "hostname": server.hostname,
            "operating_system": server.operating_system,
            "agent_version": server.agent_version,
            "is_active": server.is_active,
        },
    }


# -------------------------
# Get server
# -------------------------

@router.get("/")
async def get_server(
    database: AsyncSession = Depends(db),
    current_user: User = Depends(get_current_user),
):
    server = await server_service.get_server(database)

    if not server:
        return {
            "success": True,
            "message": "No Homexa server registered yet.",
            "data": None,
        }

    return {
        "success": True,
        "message": "Server fetched successfully.",
        "data": {
            "server_id": str(server.id),
            "name": server.name,
            "hostname": server.hostname,
            "operating_system": server.operating_system,
            "agent_version": server.agent_version,
            "is_active": server.is_active,
            "created_at": server.created_at,
            "updated_at": server.updated_at,
        },
    }


# -------------------------
# Update server
# -------------------------

@router.patch("/")
async def update_server(
    payload: ServerUpdateRequest,
    database: AsyncSession = Depends(db),
    admin: User = Depends(get_current_admin),
):
    server = await server_service.get_server(database)

    if not server:
        raise HTTPException(
            status_code=404,
            detail="Homexa server not registered.",
        )

    changes = payload.model_dump(exclude_unset=True)

    if not changes:
        raise HTTPException(
            status_code=400,
            detail="No fields provided for update.",
        )

    server = await server_service.update_server(
        server.id,
        database,
        name=changes.get("name", server.name),
        hostname=changes.get("hostname", server.hostname),
        operating_system=changes.get(
            "operating_system", server.operating_system
        ),
        agent_version=changes.get(
            "agent_version", server.agent_version
        ),
        is_active=changes.get("is_active", server.is_active),
    )
    
    return {
        "success": True,
        "message": "Server updated successfully.",
        "data": {
            "server_id": str(server.id),
            "name": server.name,
            "hostname": server.hostname,
            "operating_system": server.operating_system,
            "agent_version": server.agent_version,
            "is_active": server.is_active,
        },
    }


# -------------------------
# Server statistics
# -------------------------

@router.get("/stats")
async def get_server_stats(
    database: AsyncSession = Depends(db),
    current_user: User = Depends(get_current_user),
):
    stats = await server_service.get_server_stats(database)

    return {
        "success": True,
        "message": "Server statistics fetched successfully.",
        "data": stats,
    }
