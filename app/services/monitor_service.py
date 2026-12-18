
import os
import platform
import shutil
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import UUID

import psutil

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.server import Server
from app.models.server_drive import ServerDrive


WARNING_PERCENT = 80
CRITICAL_PERCENT = 90


def get_cpu_metrics() -> dict[str, Any]:
    """Get CPU utilization and processor information."""

    return {
        "usage_percent": psutil.cpu_percent(interval=0.5),
        "logical_cores": psutil.cpu_count(logical=True),
        "physical_cores": psutil.cpu_count(logical=False),
        "frequency_mhz": (
            psutil.cpu_freq().current
            if psutil.cpu_freq()
            else None
        ),
    }


def get_memory_metrics() -> dict[str, Any]:
    """Get RAM utilization."""

    memory = psutil.virtual_memory()
    swap = psutil.swap_memory()

    return {
        "total_bytes": memory.total,
        "available_bytes": memory.available,
        "used_bytes": memory.used,
        "usage_percent": memory.percent,
        "swap_total_bytes": swap.total,
        "swap_used_bytes": swap.used,
        "swap_usage_percent": swap.percent,
    }


def get_temperature_metrics() -> dict[str, Any]:
    """
    Read temperatures when the operating system exposes them.

    psutil temperature sensors are not supported on every Windows PC.
    """

    if not hasattr(psutil, "sensors_temperatures"):
        return {
            "supported": False,
            "sensors": [],
            "message": "Temperature sensors are not supported by this system.",
        }

    try:
        temperatures = psutil.sensors_temperatures()
    except (AttributeError, NotImplementedError, OSError):
        temperatures = {}

    sensors = []

    for sensor_name, entries in temperatures.items():
        for entry in entries:
            sensors.append({
                "sensor": sensor_name,
                "label": entry.label or sensor_name,
                "current_celsius": entry.current,
                "high_celsius": entry.high,
                "critical_celsius": entry.critical,
            })

    return {
        "supported": bool(sensors),
        "sensors": sensors,
        "message": None if sensors else (
            "No temperature sensors exposed by the operating system."
        ),
    }


def get_system_uptime() -> dict[str, Any]:
    """Get operating system boot time and uptime."""

    boot_timestamp = psutil.boot_time()
    uptime_seconds = max(0, int(time.time() - boot_timestamp))

    return {
        "boot_time": datetime.fromtimestamp(
            boot_timestamp,
            tz=timezone.utc,
        ),
        "uptime_seconds": uptime_seconds,
    }


def get_local_disk_metrics() -> list[dict[str, Any]]:
    """Read current free space from mounted local volumes."""

    disks = []
    seen = set()

    for partition in psutil.disk_partitions(all=False):
        mount_path = partition.mountpoint

        if not mount_path:
            continue

        normalized = os.path.normcase(os.path.abspath(mount_path))

        if normalized in seen:
            continue

        seen.add(normalized)

        if "cdrom" in partition.opts.lower():
            continue

        try:
            usage = shutil.disk_usage(mount_path)
        except (PermissionError, OSError):
            continue

        total = usage.total
        free = usage.free
        used = total - free

        percent = (used / total * 100) if total else 0

        if percent >= CRITICAL_PERCENT:
            status = "critical"
        elif percent >= WARNING_PERCENT:
            status = "warning"
        else:
            status = "healthy"

        disks.append({
            "mount_path": mount_path,
            "total_bytes": total,
            "used_bytes": used,
            "free_bytes": free,
            "usage_percent": round(percent, 2),
            "status": status,
        })

    return disks


def get_system_metrics() -> dict[str, Any]:
    """Collect current local Windows/Linux host metrics."""

    return {
        "hostname": platform.node(),
        "operating_system": platform.platform(),
        "platform": platform.system(),
        "cpu": get_cpu_metrics(),
        "memory": get_memory_metrics(),
        "temperature": get_temperature_metrics(),
        "uptime": get_system_uptime(),
        "disks": get_local_disk_metrics(),
        "collected_at": datetime.now(timezone.utc),
    }


async def get_registered_drive_metrics(
    server_id: UUID,
    db: AsyncSession,
) -> list[dict[str, Any]]:
    """
    Return database-registered drives with current OS free space.

    This runs on the Homexa host. It does not modify stored drive records.
    """

    result = await db.execute(
        select(ServerDrive).where(
            ServerDrive.server_id == server_id
        )
    )

    drives = []

    for drive in result.scalars().all():
        try:
            usage = shutil.disk_usage(drive.mount_path)
            total = usage.total
            free = usage.free
            used = total - free
            percent = (used / total * 100) if total else 0

            if percent >= CRITICAL_PERCENT:
                status = "critical"
            elif percent >= WARNING_PERCENT:
                status = "warning"
            else:
                status = "healthy"

            available = True

        except (PermissionError, OSError):
            total = free = used = 0
            percent = 0
            status = "unavailable"
            available = False

        drives.append({
            "drive_id": drive.id,
            "name": drive.name,
            "mount_path": drive.mount_path,
            "total_bytes": total,
            "used_bytes": used,
            "free_bytes": free,
            "usage_percent": round(percent, 2),
            "status": status,
            "is_available": available,
        })

    return drives


async def get_server_monitoring(
    server_id: UUID,
    db: AsyncSession,
) -> dict[str, Any]:
    """Return host metrics and registered Homexa drive metrics."""

    server = await db.get(Server, server_id)

    if server is None:
        raise ValueError("Server not found.")

    metrics = get_system_metrics()

    metrics["server_id"] = server.id
    metrics["server_name"] = server.name
    metrics["registered_drives"] = await get_registered_drive_metrics(
        server_id,
        db,
    )

    return metrics


async def get_storage_alerts(
    server_id: UUID,
    db: AsyncSession,
) -> list[dict[str, Any]]:
    """Generate storage alerts for registered drives."""

    drives = await get_registered_drive_metrics(
        server_id,
        db,
    )

    alerts = []

    for drive in drives:
        if drive["status"] == "unavailable":
            alerts.append({
                "type": "drive_unavailable",
                "severity": "critical",
                "drive_id": drive["drive_id"],
                "message": f"{drive['name']} is unavailable.",
            })

        elif drive["status"] == "critical":
            alerts.append({
                "type": "storage_critical",
                "severity": "critical",
                "drive_id": drive["drive_id"],
                "usage_percent": drive["usage_percent"],
                "message": (
                    f"{drive['name']} is "
                    f"{drive['usage_percent']}% full."
                ),
            })

        elif drive["status"] == "warning":
            alerts.append({
                "type": "storage_warning",
                "severity": "warning",
                "drive_id": drive["drive_id"],
                "usage_percent": drive["usage_percent"],
                "message": (
                    f"{drive['name']} is "
                    f"{drive['usage_percent']}% full."
                ),
            })

    return alerts
