
from uuid import UUID

from pydantic import BaseModel, Field


class UploadInitRequest(BaseModel):
    filename: str = Field(min_length=1, max_length=255)
    total_size: int = Field(gt=0)
    mime_type: str | None = None
    parent_id: UUID | None = None
    scope: str = "private"


class UploadInitResponse(BaseModel):
    upload_id: UUID
    chunk_size: int
    total_chunks: int
    status: str


class UploadStatusResponse(BaseModel):
    upload_id: UUID
    filename: str
    total_size: int
    uploaded_bytes: int
    remaining_bytes: int
    progress: float
    total_chunks: int
    completed_chunks: list[int]
    status: str


class UploadChunkResponse(BaseModel):
    upload_id: UUID
    chunk_index: int
    size_bytes: int
    uploaded_bytes: int
    progress: float
    message: str


class UploadCompleteResponse(BaseModel):
    file_id: UUID
    filename: str
    size_bytes: int
    message: str
