from datetime import datetime
from typing import Any, List, Optional
from sqlalchemy import String, Integer, Boolean, Text, DateTime, ForeignKey, JSON
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, generate_uuid, utc_now


class Translation(Base):
    __tablename__ = "translations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_uuid)
    bubble_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("bubbles.id", ondelete="CASCADE"), nullable=False, index=True
    )
    ocr_result_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("ocr_results.id", ondelete="SET NULL"), nullable=True, index=True
    )
    target_language: Mapped[str] = mapped_column(String(10), default="vi", nullable=False)
    translated_text: Mapped[str] = mapped_column(Text, default="", nullable=False)
    provider: Mapped[str] = mapped_column(String(100), nullable=False)
    model_name: Mapped[str] = mapped_column(String(120), nullable=False)
    prompt_version: Mapped[str] = mapped_column(String(40), default="m4_v1", nullable=False)
    # 'draft' | 'reviewed' | 'approved' | 'stale'
    status: Mapped[str] = mapped_column(String(20), default="draft", nullable=False)
    is_manual_edit: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_current: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False, index=True)
    warnings: Mapped[Optional[List[Any]]] = mapped_column(JSON, nullable=True)
    input_tokens: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    output_tokens: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )

    # Relationships
    bubble: Mapped["Bubble"] = relationship("Bubble", back_populates="translations")
    ocr_result: Mapped[Optional["OCRResult"]] = relationship("OCRResult")

