from datetime import datetime
from typing import Optional, List
from pydantic import BaseModel, Field

from app.schemas.common import BaseSchema


class ProjectBase(BaseModel):
    title: str = Field(..., min_length=1, max_length=255, description="Project title")
    description: Optional[str] = Field(None, description="Optional project description")
    source_language: str = Field("ja", max_length=10, description="Source comic language ('ja', 'auto' experimental, etc.)")
    target_language: str = Field("vi", max_length=10, description="Target translation language")
    reading_direction: str = Field("rtl", pattern="^(rtl|ltr)$", description="Reading direction ('rtl' or 'ltr')")
    translation_style: str = Field("default", max_length=50, description="Translation tone/style")
    character_notes: Optional[str] = Field(None, description="Pronoun and character notes")


class ProjectCreate(ProjectBase):
    pass


class ProjectUpdate(BaseModel):
    title: Optional[str] = Field(None, min_length=1, max_length=255)
    description: Optional[str] = None
    source_language: Optional[str] = Field(None, max_length=10)
    target_language: Optional[str] = Field(None, max_length=10)
    reading_direction: Optional[str] = Field(None, pattern="^(rtl|ltr)$")
    translation_style: Optional[str] = Field(None, max_length=50)
    character_notes: Optional[str] = None
    status: Optional[str] = Field(None, max_length=20)


class ProjectResponse(ProjectBase, BaseSchema):
    id: str
    status: str
    created_at: datetime
    updated_at: datetime


class ProjectDetailResponse(ProjectResponse):
    chapter_count: int = 0

