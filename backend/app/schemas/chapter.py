from datetime import datetime
from typing import Optional, List
from pydantic import BaseModel, Field

from app.schemas.common import BaseSchema


class ChapterBase(BaseModel):
    title: str = Field(..., min_length=1, max_length=255, description="Chapter title")
    chapter_number: int = Field(..., ge=1, description="Chapter sequential number")
    summary: Optional[str] = Field(None, description="Chapter summary")


class ChapterCreate(ChapterBase):
    pass


class ChapterUpdate(BaseModel):
    title: Optional[str] = Field(None, min_length=1, max_length=255)
    summary: Optional[str] = None
    status: Optional[str] = Field(None, max_length=20)


class ChapterResponse(ChapterBase, BaseSchema):
    id: str
    project_id: str
    status: str
    created_at: datetime


class ChapterDetailResponse(ChapterResponse):
    page_count: int = 0

