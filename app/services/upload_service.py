
import asyncio
import hashlib
import math
import os
import re
import shutil
import uuid
from pydantic import BaseModel, Field
from datetime import datetime, timedelta, timezone
from pathlib import Path
import subprocess
import aiofiles

from fastapi import UploadFile
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings

from app.models.server import Server
from app.models.server_drive import ServerDrive
from app.models.member_quota import MemberQuota
from app.models.file import File
from app.models.upload_session import UploadSession, UploadStatus
from app.models.upload_chunk import UploadChunk
from app.models.user import User
from app.services.schema.upload import UploadInitRequest 
import os
from urllib.parse import unquote, urlparse
import yt_dlp

import httpx
import mimetypes
from email.message import Message

CHUNK_SIZE = 10 * 1024 * 1024

UPLOAD_EXPIRY_HOURS = 24

MAX_UPLOAD_SIZE = settings.MAX_UPLOAD_SIZE_BYTES

# Limit concurrent writes within this Python process.
_UPLOAD_LOCKS: dict[str, asyncio.Lock] = {}
_LOCKS_GUARD = asyncio.Lock()


async def _get_upload_lock(upload_id: uuid.UUID):
    key = str(upload_id)

    async with _LOCKS_GUARD:
        lock = _UPLOAD_LOCKS.get(key)

        if lock is None:
            lock = asyncio.Lock()
            _UPLOAD_LOCKS[key] = lock

        return lock





def _generate_thumbnail(
    source_path: Path,
    storage_root: Path,
    file_id: uuid.UUID,
    mime_type: str | None,
) -> str | None:
    
    thumbnail_dir = storage_root / ".thumbnails"

    try:
        if not source_path.is_file():
            return None

        thumbnail_dir.mkdir(
            parents=True,
            exist_ok=True,
        )

        thumbnail_path = (
            thumbnail_dir / f"{file_id}.webp"
        )

        mime = (mime_type or "").lower()

        # IMAGE THUMBNAIL
        if mime.startswith("image/"):
            from PIL import Image, ImageOps

            with Image.open(source_path) as image:
                image = ImageOps.exif_transpose(image)
                image.thumbnail((480, 480))

                if image.mode not in ("RGB", "RGBA"):
                    image = image.convert("RGB")

                image.save(
                    thumbnail_path,
                    "WEBP",
                    quality=82,
                    method=5,
                )

        # VIDEO THUMBNAIL
        elif mime.startswith("video/"):
            ffmpeg = shutil.which("ffmpeg")

            if not ffmpeg:
                return None

            result = subprocess.run(
                [
                    ffmpeg,
                    "-hide_banner",
                    "-loglevel", "error",
                    "-ss", "00:00:01",
                    "-i", str(source_path),
                    "-frames:v", "1",
                    "-vf", "scale=480:-2",
                    "-y",
                    str(thumbnail_path),
                ],
                capture_output=True,
                timeout=60,
                check=False,
            )

            if result.returncode != 0:
                thumbnail_path.unlink(missing_ok=True)
                return None

        else:
            return None

        if not thumbnail_path.is_file():
            return None

        return thumbnail_path.relative_to(
            storage_root
        ).as_posix()

    except Exception:
        try:
            if "thumbnail_path" in locals():
                thumbnail_path.unlink(missing_ok=True)
        except Exception:
            pass

        return None



def _safe_filename(filename: str) -> str:
    filename = filename.replace("\\", "/").split("/")[-1].strip()

    if not filename or filename in (".", ".."):
        raise ValueError("Invalid filename.")

    filename = re.sub(
        r'[<>:"/\\|?*\x00-\x1f]',
        "_",
        filename,
    )

    if len(filename) > 255:
        raise ValueError("Filename is too long.")

    return filename


def _storage_root(drive: ServerDrive, username: str) -> Path:
    return (
            Path(drive.mount_path)
            / "HomexaData"
            / username
            / "private"
        )


def _safe_path(root: Path, relative_path: str) -> Path:
    root = root.resolve()
    target = (root / relative_path).resolve()

    try:
        target.relative_to(root)
    except ValueError:
        raise ValueError("Invalid storage path.")

    return target


def _session_directory(upload_id: uuid.UUID) -> Path:
    return (
        Path(settings.UPLOAD_TEMP_DIR)
        / str(upload_id)
    )


def _chunk_path(upload_id: uuid.UUID, index: int) -> Path:
    return _session_directory(upload_id) / f"{index}.part"


def _calculate_progress(uploaded: int, total: int) -> float:
    if total <= 0:
        return 0.0

    return round((uploaded / total) * 100, 2)


async def initialize_upload(
    *,
    user: User,
    request: UploadInitRequest,
    db: AsyncSession,
) -> UploadSession:

    filename = _safe_filename(request.filename)

    if request.scope != "private":
        raise ValueError(
            "Only private uploads are currently enabled."
        )

    if request.total_size <= 0:
        raise ValueError("Invalid file size.")

    if request.total_size > MAX_UPLOAD_SIZE:
        raise ValueError("File exceeds maximum upload size.")

    server = await db.scalar(
        select(Server).where(
            Server.is_active.is_(True)
        ).limit(1)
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

    if request.parent_id:
        parent = await db.scalar(
            select(File).where(
                File.id == request.parent_id,
                File.server_id == server.id,
                File.drive_id == drive.id,
                File.member_quota_id == quota.id,
                File.is_directory.is_(True),
                File.is_deleted.is_(False),
            )
        )

        if parent is None:
            raise ValueError("Destination folder not found.")

    reserved = getattr(quota, "reserved_bytes", None)

    if reserved is None:
        raise RuntimeError(
            "MemberQuota.reserved_bytes migration is required."
        )

    available = (
        quota.allocated_bytes
        - quota.used_bytes
        - reserved
    )

    if request.total_size > available:
        raise ValueError("Insufficient storage quota.")

    disk_free = shutil.disk_usage(drive.mount_path).free

    if request.total_size > disk_free:
        raise ValueError("Insufficient physical disk space.")

    quota.reserved_bytes += request.total_size

    total_chunks = math.ceil(
        request.total_size / CHUNK_SIZE
    )

    upload_id = uuid.uuid4()

    extension = Path(filename).suffix[:20] or None

    temp_dir = _session_directory(upload_id)
    temp_dir.mkdir(parents=True, exist_ok=False)

    session = UploadSession(
        id=upload_id,
        server_id=server.id,
        user_id=user.id,
        drive_id=drive.id,
        member_quota_id=quota.id,
        parent_id=request.parent_id,
        filename=filename,
        mime_type=request.mime_type,
        extension=extension,
        total_size=request.total_size,
        chunk_size=CHUNK_SIZE,
        total_chunks=total_chunks,
        uploaded_bytes=0,
        status=UploadStatus.UPLOADING,
        storage_path=str(temp_dir),
        expires_at=datetime.now(timezone.utc)
        + timedelta(hours=UPLOAD_EXPIRY_HOURS),
    )

    try:
        db.add(session)
        await db.commit()
        await db.refresh(session)

        return {
            "upload_id": session.id,
            "chunk_size": session.chunk_size,
            "total_chunks": session.total_chunks,
            "status": session.status.value,
        }

    except Exception:
        await db.rollback()
        shutil.rmtree(temp_dir, ignore_errors=True)
        raise


async def _get_owned_session(
    upload_id: uuid.UUID,
    user: User,
    db: AsyncSession,
) -> UploadSession:

    session = await db.scalar(
        select(UploadSession).where(
            UploadSession.id == upload_id,
            UploadSession.user_id == user.id,
        )
    )

    if session is None:
        raise ValueError("Upload session not found.")

    if session.expires_at < datetime.now(timezone.utc):
        raise ValueError("Upload session has expired.")

    return session


async def upload_chunk(
    *,
    upload_id: uuid.UUID,
    chunk_index: int,
    user: User,
    upload: UploadFile,
    db: AsyncSession,
) -> dict:

    lock = await _get_upload_lock(upload_id)

    async with lock:

        session = await _get_owned_session(
            upload_id,
            user,
            db,
        )

        if session.status != UploadStatus.UPLOADING:
            raise ValueError("Upload is not accepting chunks.")

        if not 0 <= chunk_index < session.total_chunks:
            raise ValueError("Invalid chunk index.")

        expected_size = min(
            session.chunk_size,
            session.total_size - (
                chunk_index * session.chunk_size
            ),
        )

        temp_path = (
            _session_directory(upload_id)
            / f"{chunk_index}.uploading"
        )

        final_path = _chunk_path(
            upload_id,
            chunk_index,
        )

        if final_path.exists():
            raise ValueError("Chunk already uploaded.")

        bytes_written = 0
        digest = hashlib.sha256()

        try:
            async with aiofiles.open(temp_path, "xb") as output:

                while True:
                    data = await upload.read(1024 * 1024)

                    if not data:
                        break

                    bytes_written += len(data)

                    if bytes_written > expected_size:
                        raise ValueError("Chunk is too large.")

                    digest.update(data)

                    await output.write(data)

            if bytes_written != expected_size:
                raise ValueError(
                    "Chunk size does not match expected size."
                )

            # The file is atomically renamed only after
            # the entire chunk has been written.
            os.replace(temp_path, final_path)

            chunk_record = UploadChunk(
                upload_id=upload_id,
                chunk_index=chunk_index,
                size_bytes=bytes_written,
                checksum=digest.hexdigest(),
                is_completed=True,
            )

            db.add(chunk_record)

            # Lock only for the short metadata transaction.
            locked_session = await db.scalar(
                select(UploadSession)
                .where(UploadSession.id == upload_id)
                .with_for_update()
            )

            if (
                locked_session is None
                or locked_session.status != UploadStatus.UPLOADING
            ):
                raise ValueError("Upload session is no longer active.")

            locked_session.uploaded_bytes += bytes_written

            await db.commit()

            return {
                "upload_id": str(upload_id),
                "chunk_index": chunk_index,
                "size_bytes": bytes_written,
                "uploaded_bytes": locked_session.uploaded_bytes,
                "progress": _calculate_progress(
                    locked_session.uploaded_bytes,
                    locked_session.total_size,
                ),
            }

        except Exception:
            await db.rollback()

            if temp_path.exists():
                temp_path.unlink(missing_ok=True)

            # If a chunk reached disk but its DB transaction
            # failed, remove it so it can be retried.
            if final_path.exists():
                final_path.unlink(missing_ok=True)

            raise

        finally:
            await upload.close()


async def get_upload_status(
    *,
    upload_id: uuid.UUID,
    user: User,
    db: AsyncSession,
) -> dict:

    session = await _get_owned_session(
        upload_id,
        user,
        db,
    )

    chunks = (
        await db.scalars(
            select(UploadChunk)
            .where(
                UploadChunk.upload_id == upload_id,
                UploadChunk.is_completed.is_(True),
            )
            .order_by(UploadChunk.chunk_index)
        )
    ).all()

    completed_indices = []

    # Verify physical chunk files too.
    for chunk in chunks:
        path = _chunk_path(
            upload_id,
            chunk.chunk_index,
        )

        if (
            path.is_file()
            and path.stat().st_size == chunk.size_bytes
        ):
            completed_indices.append(chunk.chunk_index)

    actual_uploaded = sum(
        min(
            session.chunk_size,
            session.total_size - (
                index * session.chunk_size
            ),
        )
        for index in completed_indices
    )

    return {
        "upload_id": str(session.id),
        "filename": session.filename,
        "total_size": session.total_size,
        "uploaded_bytes": actual_uploaded,
        "remaining_bytes": session.total_size - actual_uploaded,
        "progress": _calculate_progress(
            actual_uploaded,
            session.total_size,
        ),
        "total_chunks": session.total_chunks,
        "completed_chunks": completed_indices,
        "status": session.status.value,
    }


async def complete_upload(
    *,
    upload_id: uuid.UUID,
    user: User,
    db: AsyncSession,
) -> File:

    lock = await _get_upload_lock(upload_id)

    async with lock:

        session = await _get_owned_session(
            upload_id,
            user,
            db,
        )

        if session.status != UploadStatus.UPLOADING:
            raise ValueError("Upload cannot be completed.")

        chunks = (
            await db.scalars(
                select(UploadChunk)
                .where(
                    UploadChunk.upload_id == upload_id,
                    UploadChunk.is_completed.is_(True),
                )
                .order_by(UploadChunk.chunk_index)
            )
        ).all()

        completed = {
            chunk.chunk_index: chunk
            for chunk in chunks
        }

        if len(completed) != session.total_chunks:
            raise ValueError("Some chunks are missing.")

        temp_dir = _session_directory(upload_id)

        for index in range(session.total_chunks):
            chunk = completed.get(index)

            if chunk is None:
                raise ValueError("Missing chunk.")

            path = _chunk_path(upload_id, index)

            if (
                not path.is_file()
                or path.stat().st_size != chunk.size_bytes
            ):
                raise ValueError("Chunk file is missing or corrupted.")

        server = await db.get(Server, session.server_id)

        quota = await db.scalar(
            select(MemberQuota)
            .where(MemberQuota.id == session.member_quota_id)
            .with_for_update()
        )

        drive = await db.get(
            ServerDrive,
            session.drive_id,
        )

        if server is None or not server.is_active:
            raise ValueError("Server is unavailable.")

        if quota is None or quota.status != "active":
            raise ValueError("Storage allocation is unavailable.")

        if drive is None or not drive.is_available:
            raise ValueError("Storage drive is unavailable.")

        # Validate destination again before finalization.
        parent = None

        if session.parent_id is not None:
            parent = await db.scalar(
                select(File).where(
                    File.id == session.parent_id,
                    File.server_id == session.server_id,
                    File.member_quota_id == quota.id,
                    File.is_directory.is_(True),
                    File.is_deleted.is_(False),
                )
            )

            if parent is None:
                raise ValueError("Destination folder no longer exists.")

        root = _storage_root(
            drive,
            user.name,
        )

        if parent is not None:
            destination_dir = _safe_path(
                root,
                parent.storage_path,
            )
        else:
            destination_dir = root

        destination_dir.mkdir(
            parents=True,
            exist_ok=True,
        )

        duplicate = await db.scalar(
            select(File.id).where(
                File.server_id == session.server_id,
                File.member_quota_id == quota.id,
                File.parent_id == session.parent_id,
                File.name == session.filename,
                File.is_deleted.is_(False),
            ).limit(1)
        )

        if duplicate is not None:
            raise ValueError("A file with this name already exists.")


        final_path = destination_dir / (
            f"{uuid.uuid4().hex}_{session.filename}"
        )

        relative_path = final_path.relative_to(root).as_posix()

        assembly_path = destination_dir / (
            f".{upload_id}.assembling"
        )

        digest = hashlib.sha256()
        assembled_size = 0

        try:
            async with aiofiles.open(assembly_path, "xb") as output:

                for index in range(session.total_chunks):

                    chunk_path = _chunk_path(
                        upload_id,
                        index,
                    )

                    async with aiofiles.open(
                        chunk_path,
                        "rb",
                    ) as source:

                        while True:
                            data = await source.read(1024 * 1024)

                            if not data:
                                break

                            assembled_size += len(data)
                            digest.update(data)

                            await output.write(data)

            if assembled_size != session.total_size:
                raise ValueError("Final file size mismatch.")

            # Reserve and actual quota accounting are reconciled
            # inside the final DB transaction.
            if quota.reserved_bytes < session.total_size:
                raise ValueError("Quota reservation is missing.")

            # Prevent physical overwrite.
            os.replace(assembly_path, final_path)


            file_id = uuid.uuid4()

            thumbnail_path = await asyncio.to_thread(
                _generate_thumbnail,
                final_path,
                root,
                file_id,
                session.mime_type,
            )

            file_record = File(
                id=file_id,
                server_id=session.server_id,
                drive_id=session.drive_id,
                member_quota_id=session.member_quota_id,
                shared_quota_id=None,
                owner_user_id=user.id,
                uploaded_by_user_id=user.id,
                parent_id=session.parent_id,
                name=session.filename,
                original_name=session.filename,
                storage_path=relative_path,
                thumbnail_path=thumbnail_path,
                mime_type=session.mime_type,
                extension=session.extension,
                size_bytes=assembled_size,
                checksum=digest.hexdigest(),
                scope="private",
                is_directory=False,
                is_deleted=False,
            )

            db.add(file_record)

            quota.reserved_bytes -= session.total_size
            quota.used_bytes += session.total_size

            session.status = UploadStatus.COMPLETED

            await db.commit()
            await db.refresh(file_record)

            shutil.rmtree(
                temp_dir,
                ignore_errors=True,
            )

            return file_record

        except Exception:
            await db.rollback()
            
            if "thumbnail_path" in locals() and thumbnail_path:
                _safe_path(root, thumbnail_path).unlink(missing_ok=True)
                
            if assembly_path.exists():
                assembly_path.unlink(missing_ok=True)

            # Do not remove the original chunks here.
            # A failed finalization must remain retryable.
            raise


async def cancel_upload(
    *,
    upload_id: uuid.UUID,
    user: User,
    db: AsyncSession,
) -> None:

    lock = await _get_upload_lock(upload_id)

    async with lock:

        session = await _get_owned_session(
            upload_id,
            user,
            db,
        )

        if session.status == UploadStatus.COMPLETED:
            raise ValueError("Completed uploads cannot be cancelled.")

        if session.status != UploadStatus.UPLOADING:
            raise ValueError("Upload cannot be cancelled.")

        quota = await db.scalar(
            select(MemberQuota)
            .where(MemberQuota.id == session.member_quota_id)
            .with_for_update()
        )

        if quota is not None:
            quota.reserved_bytes = max(
                0,
                quota.reserved_bytes - session.total_size,
            )

        session.status = UploadStatus.CANCELLED

        await db.commit()

        shutil.rmtree(
            _session_directory(upload_id),
            ignore_errors=True,
        )










class External_media_download(BaseModel):
    url: str
    scope: str = "private" 
    




async def external_file(
    request: External_media_download,
    user: User,
    db: AsyncSession,
) -> File:

    # --------------------------------------------------
    # 1. VALIDATE REQUEST
    # --------------------------------------------------

    if request.scope != "private":
        raise ValueError(
            "Only private downloads are currently enabled."
        )

    parsed_url = urlparse(request.url)

    if (
        parsed_url.scheme not in ("http", "https")
        or not parsed_url.hostname
    ):
        raise ValueError("Invalid download URL.")

    hostname = parsed_url.hostname.lower()

    is_youtube = (
        hostname == "youtube.com"
        or hostname.endswith(".youtube.com")
        or hostname == "youtu.be"
    )

    # --------------------------------------------------
    # 2. GET SERVER AND STORAGE ALLOCATION
    # --------------------------------------------------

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
        raise ValueError(
            "No active private storage allocation."
        )

    drive = await db.get(
        ServerDrive,
        quota.drive_id,
    )

    if drive is None or not drive.is_available:
        raise ValueError("Storage drive is unavailable.")

    if quota.reserved_bytes is None:
        raise RuntimeError(
            "MemberQuota.reserved_bytes migration is required."
        )

    available = (
        quota.allocated_bytes
        - quota.used_bytes
        - quota.reserved_bytes
    )

    if available <= 0:
        raise ValueError("No available storage quota.")

    disk_free = shutil.disk_usage(
        drive.mount_path
    ).free

    if disk_free <= 0:
        raise ValueError("No physical disk space available.")

    # Release the initial database lock.
    # Quota is checked again under a lock before finalization.
    await db.commit()

    # --------------------------------------------------
    # 3. PREPARE DIRECTORIES
    # --------------------------------------------------

    upload_id = uuid.uuid4()

    root = _storage_root(
        drive,
        user.name,
    )

    downloads_dir = root / "downloads"

    downloads_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    root.mkdir(
        parents=True,
        exist_ok=True,
    )

    temp_dir = (
        downloads_dir / ".incoming" / str(upload_id)
    )

    temp_dir.mkdir(
        parents=True,
        exist_ok=False,
    )

    downloaded_path = None
    final_path = None
    finalized = False

    digest = hashlib.sha256()

    try:

        # ==============================================
        # 4A. YOUTUBE DOWNLOAD
        # ==============================================

        if is_youtube:

            ydl_opts = {
                "format": (
                    "bestvideo[height<=2160]+bestaudio/"
                    "best[height<=2160]/"
                    "bestvideo+bestaudio/"
                    "best"
                ),

                "merge_output_format": "mp4",

                "outtmpl": str(
                    temp_dir / "download.%(ext)s"
                ),

                "noplaylist": True,

                "quiet": True,
                "no_warnings": True,

                "overwrites": True,
                "continuedl": True,

                "retries": 10,
                "fragment_retries": 10,
                "file_access_retries": 3,
                "extractor_retries": 5,

                "concurrent_fragment_downloads": 1,

                "ignoreerrors": False,
            }

            # Explicit FFmpeg location when available.
            ffmpeg_path = shutil.which("ffmpeg")

            if ffmpeg_path:
                ydl_opts["ffmpeg_location"] = (
                    ffmpeg_path
                )

            def download_youtube():

                with yt_dlp.YoutubeDL(
                    ydl_opts
                ) as ydl:

                    return ydl.extract_info(
                        request.url,
                        download=True,
                    )

            try:

                info = await asyncio.to_thread(
                    download_youtube
                )

            except yt_dlp.utils.DownloadError as exc:

                raise ValueError(
                    "YouTube download failed. "
                    "HTTP 403 may indicate an expired media URL, "
                    "YouTube access restrictions, or extractor "
                    "compatibility issues. Update yt-dlp and retry. "
                    f"Details: {str(exc)}"
                ) from exc

            if not info:
                raise ValueError(
                    "Unable to extract YouTube video information."
                )

            # Find final downloaded media file.
            candidates = [
                path
                for path in temp_dir.iterdir()
                if (
                    path.is_file()
                    and not path.name.endswith(
                        (
                            ".part",
                            ".ytdl",
                            ".json",
                        )
                    )
                    and path.suffix.lower() not in (
                        ".jpg",
                        ".jpeg",
                        ".png",
                        ".webp",
                    )
                )
            ]

            if not candidates:
                raise ValueError(
                    "YouTube download did not produce a media file."
                )

            downloaded_path = max(
                candidates,
                key=lambda path: path.stat().st_size,
            )

            filename = _safe_filename(
                f"{info.get('title') or 'youtube_video'}"
                f"{downloaded_path.suffix}"
            )

            mime_type = (
                mimetypes.guess_type(filename)[0]
                or "application/octet-stream"
            )

        # ==============================================
        # 4B. DIRECT URL DOWNLOAD
        # ==============================================

        else:

            async with httpx.AsyncClient(
                follow_redirects=True,
                timeout=httpx.Timeout(
                    connect=30.0,
                    read=120.0,
                    write=30.0,
                    pool=30.0,
                ),
            ) as client:

                async with client.stream(
                    "GET",
                    request.url,
                ) as response:

                    response.raise_for_status()

                    content_length = response.headers.get(
                        "content-length"
                    )

                    expected_remote_size = None

                    if (
                        content_length
                        and content_length.isdigit()
                    ):
                        expected_remote_size = int(
                            content_length
                        )

                    if (
                        expected_remote_size is not None
                        and expected_remote_size > available
                    ):
                        raise ValueError(
                            "Remote file exceeds available storage quota."
                        )

                    # Get filename from Content-Disposition.
                    disposition = Message()

                    disposition["content-disposition"] = (
                        response.headers.get(
                            "content-disposition",
                            "",
                        )
                    )

                    filename = disposition.get_filename()

                    if not filename:
                        filename = Path(
                            unquote(parsed_url.path)
                        ).name

                    if not filename:
                        filename = "downloaded_file"

                    filename = _safe_filename(
                        filename
                    )

                    mime_type = (
                        response.headers.get(
                            "content-type",
                            "application/octet-stream",
                        )
                        .split(";")[0]
                        .strip()
                    )

                    downloaded_path = (
                        temp_dir / "download.tmp"
                    )

                    downloaded_size = 0

                    async with aiofiles.open(
                        downloaded_path,
                        "xb",
                    ) as output:

                        async for data in response.aiter_bytes(
                            chunk_size=1024 * 1024
                        ):

                            downloaded_size += len(data)

                            if downloaded_size > available:
                                raise ValueError(
                                    "Downloaded file exceeds "
                                    "available storage quota."
                                )

                            if downloaded_size > shutil.disk_usage(
                                drive.mount_path
                            ).free:
                                raise ValueError(
                                    "Insufficient physical disk space."
                                )

                            await output.write(data)

                    # Validate Content-Length only when the response
                    # is not compressed/transformed.
                    content_encoding = response.headers.get(
                        "content-encoding",
                        "identity",
                    ).lower()

                    if (
                        expected_remote_size is not None
                        and content_encoding == "identity"
                        and downloaded_size != expected_remote_size
                    ):
                        raise ValueError(
                            "Downloaded file size does not match "
                            "the remote Content-Length."
                        )

        # ==============================================
        # 5. VERIFY FINAL FILE
        # ==============================================

        if (
            downloaded_path is None
            or not downloaded_path.is_file()
        ):
            raise ValueError(
                "Downloaded file not found."
            )

        actual_size = downloaded_path.stat().st_size

        if actual_size <= 0:
            raise ValueError(
                "Downloaded file is empty."
            )

        if actual_size > available:
            raise ValueError(
                "Downloaded file exceeds available storage quota."
            )

        if actual_size > shutil.disk_usage(
            drive.mount_path
        ).free:
            raise ValueError(
                "Insufficient physical disk space."
            )

        # Calculate SHA-256 checksum.
        async with aiofiles.open(
            downloaded_path,
            "rb",
        ) as source:

            while True:

                data = await source.read(
                    1024 * 1024
                )

                if not data:
                    break

                digest.update(data)

        # ==============================================
        # 6. MOVE TO PERMANENT STORAGE
        # ==============================================

        final_path = downloads_dir / (
            f"{uuid.uuid4().hex}_{filename}"
        )

        relative_path = final_path.relative_to(
            root
        ).as_posix()

        if final_path.exists():
            raise ValueError(
                "Storage destination already exists."
            )

        os.replace(
            downloaded_path,
            final_path,
        )

        # ==============================================
        # 7. LOCK AND VALIDATE QUOTA
        # ==============================================

        locked_quota = await db.scalar(
            select(MemberQuota)
            .where(
                MemberQuota.id == quota.id,
                MemberQuota.status == "active",
            )
            .with_for_update()
        )

        if locked_quota is None:
            raise ValueError(
                "Storage allocation is unavailable."
            )

        if locked_quota.reserved_bytes is None:
            raise RuntimeError(
                "MemberQuota.reserved_bytes migration is required."
            )

        current_available = (
            locked_quota.allocated_bytes
            - locked_quota.used_bytes
            - locked_quota.reserved_bytes
        )

        if actual_size > current_available:
            raise ValueError(
                "Insufficient storage quota. "
                "Another upload may have consumed the available space."
            )

        current_disk_free = shutil.disk_usage(
            drive.mount_path
        ).free

        if actual_size > current_disk_free:
            raise ValueError(
                "Insufficient physical disk space."
            )
        
        
        downloads_folder = await db.scalar(
            select(File).where(
                File.server_id == server.id,
                File.member_quota_id == locked_quota.id,
                File.parent_id.is_(None),
                File.name == "Downloads",
                File.is_directory.is_(True),
                File.is_deleted.is_(False),
            ).limit(1)
        )

        if downloads_folder is None:
            downloads_folder = File(
                server_id=server.id,
                drive_id=drive.id,
                member_quota_id=locked_quota.id,
                shared_quota_id=None,
                owner_user_id=user.id,
                uploaded_by_user_id=user.id,
                parent_id=None,
                name="Downloads",
                original_name="Downloads",
                storage_path="downloads",
                mime_type=None,
                extension=None,
                size_bytes=0,
                scope="private",
                is_directory=True,
                is_deleted=False,
            )

            db.add(downloads_folder)
            await db.flush()
    
        file_id = uuid.uuid4()

        thumbnail_path = await asyncio.to_thread(
            _generate_thumbnail,
            final_path,
            root,
            file_id,
            mime_type,
        )

        file_record = File(
            id=file_id,
            server_id=server.id,
            drive_id=drive.id,
            member_quota_id=locked_quota.id,
            shared_quota_id=None,
            owner_user_id=user.id,
            uploaded_by_user_id=user.id,
            parent_id=downloads_folder.id,
            name=filename,
            original_name=filename,
            storage_path=relative_path,
            thumbnail_path=thumbnail_path,
            mime_type=mime_type,
            extension=Path(filename).suffix or None,
            size_bytes=actual_size,
            checksum=digest.hexdigest(),
            scope="private",
            is_directory=False,
            is_deleted=False,
        )

        db.add(file_record)

        # Update actual quota usage.
        locked_quota.used_bytes += actual_size

        await db.commit()

        finalized = True

        await db.refresh(
            file_record
        )

        return file_record

    except Exception:

        await db.rollback()
        if "thumbnail_path" in locals() and thumbnail_path:
            _safe_path(root, thumbnail_path).unlink(missing_ok=True)
        # Remove permanent file if DB finalization failed.
        if (
            not finalized
            and final_path is not None
        ):
            final_path.unlink(
                missing_ok=True
            )

        raise

    finally:

        # Remove temporary download files.
        shutil.rmtree(
            temp_dir,
            ignore_errors=True,
        )
