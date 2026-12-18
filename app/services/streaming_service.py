
import mimetypes
from pathlib import Path
from urllib.parse import quote
from uuid import UUID

import aiofiles

from fastapi import HTTPException
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession
from app.models.user import User
from app.services.download_service import (
    _get_authorized_file,
    _resolve_file_path,
)


STREAM_CHUNK_SIZE = 1024 * 1024  # 1 MiB


def parse_range_header(
    range_header: str | None,
    file_size: int,
) -> tuple[int, int] | None:
    """
    Parse a single HTTP byte range.

    Supported:
        bytes=0-1023
        bytes=500-
        bytes=-500

    Returns None when no range was requested.
    Raises HTTPException 416 for invalid or unsatisfiable ranges.
    """

    if range_header is None:
        return None

    def invalid_range():
        return HTTPException(
            status_code=416,
            detail="Requested byte range is not satisfiable.",
            headers={"Content-Range": f"bytes */{file_size}"},
        )

    if file_size <= 0:
        raise invalid_range()

    if not range_header.startswith("bytes="):
        raise invalid_range()

    value = range_header[6:].strip()

    # Multiple ranges are not supported by this endpoint.
    if "," in value or "-" not in value:
        raise invalid_range()

    start_text, end_text = value.split("-", 1)

    try:
        if start_text == "":
            # Suffix range: bytes=-500 means last 500 bytes.
            suffix_length = int(end_text)

            if suffix_length <= 0:
                raise invalid_range()

            start = max(file_size - suffix_length, 0)
            end = file_size - 1

        else:
            start = int(start_text)

            if start < 0 or start >= file_size:
                raise invalid_range()

            if end_text == "":
                end = file_size - 1
            else:
                end = int(end_text)

                if end < start:
                    raise invalid_range()

                end = min(end, file_size - 1)

    except ValueError:
        raise invalid_range()

    return start, end


async def stream_video(
    file_id: UUID,
    server_id: UUID,
    user: User,
    db: AsyncSession,
    range_header: str | None = None
) -> StreamingResponse:
    """
    Stream a video or other media file with HTTP Range support.

    The API route should pass the incoming request's Range header.
    """

    file, drive, allocation_id = await _get_authorized_file(
        file_id,
        server_id,
        user.id,
        db,
    )
    

    path = _resolve_file_path(
        drive,
        user,
        file.scope,
        file.storage_path,
    )
    

    if not path.exists() or not path.is_file():
        raise HTTPException(
            status_code=404,
            detail="Physical file not found.",
        )

    file_size = path.stat().st_size

    if file_size <= 0:
        raise HTTPException(
            status_code=416,
            detail="Cannot stream an empty file.",
            headers={"Content-Range": "bytes */0"},
        )

    byte_range = parse_range_header(
        range_header,
        file_size,
    )

    if byte_range is None:
        start = 0
        end = file_size - 1
        status_code = 200
    else:
        start, end = byte_range
        status_code = 206

    content_length = end - start + 1

    async def stream_iterator():
        async with aiofiles.open(path, "rb") as source:
            await source.seek(start)

            remaining = content_length

            while remaining > 0:
                chunk = await source.read(
                    min(STREAM_CHUNK_SIZE, remaining)
                )

                if not chunk:
                    break

                remaining -= len(chunk)
                yield chunk

    media_type = (
        file.mime_type
        or mimetypes.guess_type(file.original_name or file.name)[0]
        or "application/octet-stream"
    )

    filename = quote(file.original_name or file.name)

    headers = {
        "Accept-Ranges": "bytes",
        "Content-Length": str(content_length),
        "Content-Disposition": f"inline; filename*=UTF-8''{filename}",
        "Cache-Control": "private, no-store",
        "X-Content-Type-Options": "nosniff",
    }

    if status_code == 206:
        headers["Content-Range"] = (
            f"bytes {start}-{end}/{file_size}"
        )

    return StreamingResponse(
        stream_iterator(),
        status_code=status_code,
        media_type=media_type,
        headers=headers,
    )
