
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.server import Server
from app.models.server_drive import ServerDrive


async def get_server(db: AsyncSession) -> Server | None:
    """Return the registered Homexa server, if one exists."""

    result = await db.execute(
        select(Server).order_by(Server.created_at.asc()).limit(1)
    )
    return result.scalar_one_or_none()


async def get_server_by_id(
    server_id: UUID,
    db: AsyncSession,
) -> Server | None:
    """Get a server by its UUID."""

    return await db.get(Server, server_id)


async def create_server(
    db: AsyncSession,
    name: str = "Homexa Home Server",
    hostname: str | None = None,
    operating_system: str | None = None,
    agent_version: str | None = None,
) -> Server:
    """Register the first physical Homexa server."""

    existing = await db.scalar(
        select(Server.id).limit(1)
    )

    if existing is not None:
        raise ValueError("A Homexa server is already registered.")

    server = Server(
        name=name.strip(),
        hostname=hostname,
        operating_system=operating_system,
        agent_version=agent_version,
        is_active=True,
    )

    db.add(server)

    try:
        await db.commit()
        await db.refresh(server)
    except Exception:
        await db.rollback()
        raise

    return server


async def update_server(
    server_id: UUID,
    db: AsyncSession,
    name: str | None = None,
    hostname: str | None = None,
    operating_system: str | None = None,
    agent_version: str | None = None,
    is_active: bool | None = None,
) -> Server | None:
    """Update server configuration."""

    server = await get_server_by_id(server_id, db)

    if server is None:
        return None

    if name is not None:
        if not name.strip():
            raise ValueError("Server name cannot be empty.")
        server.name = name.strip()

    if hostname is not None:
        server.hostname = hostname

    if operating_system is not None:
        server.operating_system = operating_system

    if agent_version is not None:
        server.agent_version = agent_version

    if is_active is not None:
        server.is_active = is_active

    try:
        await db.commit()
        await db.refresh(server)
    except Exception:
        await db.rollback()
        raise

    return server


async def get_server_stats(db: AsyncSession) -> dict | None:
    """Return server information and aggregated drive statistics."""

    server = await get_server(db)

    if server is None:
        return None

    result = await db.execute(
        select(
            func.count(ServerDrive.id),
            func.coalesce(func.sum(ServerDrive.total_bytes), 0),
            func.coalesce(func.sum(ServerDrive.free_bytes), 0),
            func.coalesce(func.sum(ServerDrive.used_bytes), 0),
        ).where(
            ServerDrive.server_id == server.id,
            ServerDrive.is_available.is_(True),
        )
    )

    drive_count, total_bytes, free_bytes, used_bytes = result.one()

    return {
        "server_id": server.id,
        "name": server.name,
        "hostname": server.hostname,
        "operating_system": server.operating_system,
        "agent_version": server.agent_version,
        "is_active": server.is_active,
        "drive_count": drive_count,
        "total_bytes": total_bytes,
        "free_bytes": free_bytes,
        "used_bytes": used_bytes,
    }
