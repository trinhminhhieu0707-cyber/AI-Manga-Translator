from datetime import datetime
from typing import Any, Dict, Optional
from pydantic import BaseModel, Field

from app.schemas.common import BaseSchema


class JobResponse(BaseSchema):
    id: str
    chapter_id: Optional[str] = None
    page_id: Optional[str] = None
    parent_job_id: Optional[str] = None
    job_type: str
    status: str
    current_stage: Optional[str] = None
    progress: int
    error_message: Optional[str] = None
    retry_count: int
    params: Optional[Dict[str, Any]] = None
    created_at: datetime
    updated_at: datetime
    is_simulation: bool = Field(False, description="True only for simulated demo jobs")
    sub_jobs_summary: Optional[Dict[str, int]] = None


class JobCancelResponse(BaseModel):
    id: str
    status: str
    message: str


class DemoJobCreate(BaseModel):
    delay_per_stage_seconds: float = Field(0.5, ge=0.0, le=10.0, description="Simulated stage duration")


class DetectJobRequest(BaseModel):
    force: bool = Field(False, description="Force re-run bypassing stage input_hash cache")
    source_language: Optional[str] = Field(None, max_length=10, description="Override project source_language ('ja' or experimental 'auto')")
    detection_provider: Optional[str] = Field(None, description="Optional override detection provider name")
    ocr_provider: Optional[str] = Field(None, description="Optional override OCR provider name")
    preserve_manual: bool = Field(True, description="Keep manually added/edited bubbles and locked reading orders")


class RetryPageRequest(BaseModel):
    source_language: Optional[str] = Field(None, max_length=10)
    preserve_manual: bool = Field(True)

