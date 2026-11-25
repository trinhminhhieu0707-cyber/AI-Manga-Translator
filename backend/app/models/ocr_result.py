from datetime import datetime
from typing import Optional
from sqlalchemy import String, Float, Boolean, Text, DateTime, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, generate_uuid, utc_now


class OCRResult(Base):
    __tablename__ = "ocr_results"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_uuid)
    bubble_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("bubbles.id", ondelete="CASCADE"), nullable=False, index=True
    )
    provider: Mapped[str] = mapped_column(String(100), nullable=False)
    provider_version: Mapped[str] = mapped_column(String(50), nullable=False)
    source_text: Mapped[str] = mapped_column(Text, default="", nullable=False)
    detected_language: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)
    confidence: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    # 'vertical' | 'horizontal' | 'unknown'
    orientation: Mapped[str] = mapped_column(String(20), default="unknown", nullable=False)
    is_manual_edit: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_current: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False, index=True)
    # 'valid' | 'invalidated'
    status: Mapped[str] = mapped_column(String(20), default="valid", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)

    # Relationships
    bubble: Mapped["Bubble"] = relationship("Bubble", back_populates="ocr_results")

