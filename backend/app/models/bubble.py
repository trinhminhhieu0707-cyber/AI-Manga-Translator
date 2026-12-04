from datetime import datetime
from typing import Any, Dict, List, Optional
from sqlalchemy import String, Integer, Float, Boolean, DateTime, ForeignKey, JSON
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, generate_uuid, utc_now


class Bubble(Base):
    __tablename__ = "bubbles"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_uuid)
    page_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("pages.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # Reserved for future panel detection (explicitly NO FK at MVP per Spec v3)
    panel_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    # 'speech' | 'sfx' | 'narration' | 'unknown'
    bubble_type: Mapped[str] = mapped_column(String(20), default="unknown", nullable=False)
    # Original image pixel coordinates:
    # {"bbox": [x1, y1, x2, y2], "polygon": ..., "bubble_bbox": [...], "text_regions": [...], "source_class": "..."}
    geometry: Mapped[Dict[str, Any]] = mapped_column(JSON, nullable=False)
    # Reserved for M3 inpainting pixel mask
    mask_path: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    reading_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    # Reserved for speaker attribution (NO FK at MVP)
    speaker_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    confidence: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    # 'detected' | 'needs_review' | 'reviewed' | 'manual'
    status: Mapped[str] = mapped_column(String(30), default="detected", nullable=False)
    is_manual: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    order_locked: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_ignored: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )

    # Relationships
    page: Mapped["Page"] = relationship("Page", back_populates="bubbles")
    ocr_results: Mapped[List["OCRResult"]] = relationship(
        "OCRResult", back_populates="bubble", cascade="all, delete-orphan", order_by="OCRResult.created_at.asc()"
    )
    translations: Mapped[List["Translation"]] = relationship(
        "Translation", back_populates="bubble", cascade="all, delete-orphan", order_by="Translation.created_at.asc()"
    )

