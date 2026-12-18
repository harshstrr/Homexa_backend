
import uuid
import threading
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
import asyncio
from app.models.external_download import ExternalDownload
from app.models.server import Server
from app.models.server_drive import ServerDrive
from app.models.member_quota import MemberQuota
from app.models.user import User

from app.services.upload_service import External_media_download , external_file
from datetime import datetime, timezone
from app.core.database import AsyncSessionLocal

# job_id -> running task (keeps a reference so it isn't garbage collected)
_running: dict[uuid.UUID, asyncio.Task] = {}


async def _run_download(job_id: uuid.UUID) -> None:
    async with AsyncSessionLocal() as db:
        job = await db.get(ExternalDownload, job_id)
        user = await db.get(User, job.user_id)
        request = External_media_download(url=job.url, scope=job.scope)

        try:
            file_record = await external_file(request=request, user=user, db=db)

            await db.refresh(job)
            job.status = "completed"
            job.file_id = file_record.id
            job.filename = file_record.name
            job.downloaded_bytes = job.total_bytes = file_record.size_bytes
            job.progress = 100
            job.finished_at = datetime.now(timezone.utc)
            await db.commit()

        except asyncio.CancelledError:
            await db.rollback()
            job = await db.get(ExternalDownload, job_id)
            job.status = "cancelled"
            job.finished_at = datetime.now(timezone.utc)
            await db.commit()
            raise

        except Exception as exc:
            await db.rollback()
            job = await db.get(ExternalDownload, job_id)
            job.status = "failed"
            job.error_message = str(exc)[:1000]
            job.finished_at = datetime.now(timezone.utc)
            await db.commit()


def _cleanup(job_id):
    def done(_task):
        _running.pop(job_id, None)
    return done


async def create_external_download(*, db, user, request) -> dict:
    try:
        if request.scope != "private":
            raise ValueError("Only private downloads are currently enabled.")

        server = await db.scalar(
            select(Server)
            .where(Server.is_active.is_(True))
            .limit(1)
        )

        if server is None:
            raise ValueError("Homexa server is unavailable.")

        quota = await db.scalar(
            select(MemberQuota)
            .where(
                MemberQuota.server_id == server.id,
                MemberQuota.user_id == user.id,
                MemberQuota.status == "active",
            )
            .with_for_update()
        )

    
        if quota is None:
            raise ValueError("No active private storage allocation.")

        drive = await db.get(ServerDrive, quota.drive_id)

        if drive is None or not drive.is_available:
            raise ValueError("Storage drive is unavailable.")

        available = (
            quota.allocated_bytes
            - quota.used_bytes
            - quota.reserved_bytes
        )

        if available <= 0:
            raise ValueError("No available storage quota.")

        

        job = ExternalDownload(
            id=uuid.uuid4(),
            server_id=server.id,
            user_id=user.id,
            drive_id=drive.id,
            member_quota_id=quota.id,
            url=str(request.url),
            scope=request.scope,
            status="downloading",          # not "queued", so no worker will claim it
            started_at=datetime.now(timezone.utc),
            downloaded_bytes=0,
            progress=0,
            attempts=1,
        )
        db.add(job)
        await db.commit()                  # commit BEFORE starting the task
        await db.refresh(job)

        task = asyncio.create_task(_run_download(job.id))
        _running[job.id] = task
        task.add_done_callback(_cleanup(job.id))

        return {
            "job_id": str(job.id),
            "status": job.status,
            "message": "Download started.",
        }

    except Exception as e:
        raise HTTPException(detail=str(e))

async def get_external_download(
    *,
    db: AsyncSession,
    user: User,
    job_id: uuid.UUID,
) -> dict:

    job = await db.scalar(
        select(ExternalDownload).where(
            ExternalDownload.id == job_id,
            ExternalDownload.user_id == user.id,
        )
    )

    if job is None:
        raise ValueError("Download job not found.")

    return {
        "job_id": str(job.id),
        "status": job.status,
        "filename": job.filename,
        "downloaded_bytes": job.downloaded_bytes,
        "total_bytes": job.total_bytes,
        "progress": job.progress,
        "error": job.error_message,
        "file_id": str(job.file_id) if job.file_id else None,
        "created_at": job.created_at,
        "started_at": job.started_at,
        "finished_at": job.finished_at,
    }


async def list_external_downloads(
    *,
    db: AsyncSession,
    user: User,
) -> list[dict]:

    jobs = (
        await db.scalars(
            select(ExternalDownload)
            .where(ExternalDownload.user_id == user.id)
            .order_by(ExternalDownload.created_at.desc())
        )
    ).all()

    return [
        {
            "job_id": str(job.id),
            "status": job.status,
            "filename": job.filename,
            "downloaded_bytes": job.downloaded_bytes,
            "total_bytes": job.total_bytes,
            "progress": job.progress,
            "error": job.error_message,
            "file_id": str(job.file_id) if job.file_id else None,
            "created_at": job.created_at,
            "started_at": job.started_at,
            "finished_at": job.finished_at,
        }
        for job in jobs
    ]


async def cancel_external_download(*, db, user, job_id):
    job = await db.scalar(
        select(ExternalDownload)
        .where(ExternalDownload.id == job_id, ExternalDownload.user_id == user.id)
        .with_for_update()
    )
    if job is None:
        raise ValueError("Download job not found.")
    if job.status in ("completed", "failed", "cancelled"):
        raise ValueError("Download is already finished.")

    task = _running.get(job_id)
    if task:
        task.cancel()          # _run_download marks it cancelled
    else:
        job.status = "cancelled"
        job.finished_at = datetime.now(timezone.utc)
        await db.commit()
