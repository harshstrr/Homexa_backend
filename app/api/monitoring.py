
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import db
from app.models.user import User
from app.api.auth import get_current_admin
from app.services import server_service, monitor_service


router = APIRouter(prefix="/monitoring", tags=["Server Monitoring"])


@router.get("/")
async def get_monitoring(
    database: AsyncSession = Depends(db),
    # current_user: User = Depends(get_current_admin),
):
    server = await server_service.get_server(database)

    if server is None or not server.is_active:
        raise HTTPException(
            status_code=503,
            detail="Homexa server is unavailable.",
        )

    try:
        metrics = await monitor_service.get_server_monitoring(
            server_id=server.id,
            db=database,
        )

        return {
            "success": True,
            "message": "Server monitoring retrieved successfully.",
            "data": metrics,
        }

    except ValueError as exc:
        raise HTTPException(
            status_code=404,
            detail=str(exc),
        )


@router.get("/alerts")
async def get_storage_alerts(
    database: AsyncSession = Depends(db),
    current_user: User = Depends(get_current_admin),
):
    server = await server_service.get_server(database)

    if server is None or not server.is_active:
        raise HTTPException(
            status_code=503,
            detail="Homexa server is unavailable.",
        )

    alerts = await monitor_service.get_storage_alerts(
        server_id=server.id,
        db=database,
    )

    return {
        "success": True,
        "message": "Storage alerts retrieved successfully.",
        "data": {
            "total_alerts": len(alerts),
            "alerts": alerts,
        },
    }
