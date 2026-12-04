from datetime import datetime
from typing import List, Optional
from sqlalchemy import String, Integer, Text, DateTime
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, generate_uuid, utc_now


class Project(Base):
    __tablename__ = "projects"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_uuid)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    source_language: Mapped[str] = mapped_column(String(10), default="ja", nullable=False)
    target_language: Mapped[str] = mapped_column(String(10), default="vi", nullable=False)
    reading_direction: Mapped[str] = mapped_column(String(10), default="rtl", nullable=False)
    translation_style: Mapped[str] = mapped_column(String(50), default="default", nullable=False)
    character_notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    context_window_pages: Mapped[int] = mapped_column(Integer, default=2, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="active", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )

    # Relationships
    chapters: Mapped[List["Chapter"]] = relationship(
        "Chapter", back_populates="project", cascade="all, delete-orphan", order_by="Chapter.chapter_number"
    )
    glossary_entries: Mapped[List["GlossaryEntry"]] = relationship(
        "GlossaryEntry", back_populates="project", cascade="all, delete-orphan"
    )
    translation_memory_entries: Mapped[List["TranslationMemory"]] = relationship(
        "TranslationMemory", back_populates="project", cascade="all, delete-orphan"
    )

