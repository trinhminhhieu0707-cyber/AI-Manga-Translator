from datetime import datetime
from typing import Optional, List
from pydantic import BaseModel, Field

from app.schemas.common import BaseSchema


class AssetResponse(BaseSchema):
    id: str
    page_id: str
    asset_type: str
    file_path: str
    mime_type: str
    checksum: str
    version: int
    status: str = "active"
    metadata_json: Optional[dict] = None
    created_at: datetime


class PageResponse(BaseSchema):
    id: str
    chapter_id: str
    page_number: int
    original_filename: str
    width: int
    height: int
    file_size: int
    checksum: str
    detected_source_language: Optional[str] = None
    status: str
    low_resolution: bool = False
    low_resolution_warning: Optional[str] = None
    bubble_count: int = 0
    needs_review_count: int = 0
    ignored_count: int = 0
    active_job_id: Optional[str] = None
    active_job_status: Optional[str] = None
    active_job_stage: Optional[str] = None
    active_job_progress: Optional[int] = None
    last_error: Optional[str] = None
    created_at: datetime
    thumbnail_url: Optional[str] = None
    image_url: Optional[str] = None


class PageDetailResponse(PageResponse):
    assets: List[AssetResponse] = []


class PageReorderItem(BaseModel):
    page_id: str
    page_number: int = Field(..., ge=1)


class ReorderPagesRequest(BaseModel):
    orders: List[PageReorderItem]


class UploadRejectedItem(BaseModel):
    filename: str
    reason: str
    error_code: str


class UploadBatchResponse(BaseModel):
    accepted: List[PageResponse]
    rejected: List[UploadRejectedItem]
    total_accepted: int
    total_rejected: int

