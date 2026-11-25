from datetime import datetime
from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, Field, field_validator

from app.schemas.common import BaseSchema


BubbleTypeLiteral = Literal["speech", "sfx", "narration", "unknown"]
OrientationLiteral = Literal["vertical", "horizontal", "unknown"]


def _validate_bbox(bbox: Any) -> List[float]:
    if not isinstance(bbox, (list, tuple)) or len(bbox) != 4:
        raise ValueError("geometry.bbox must be a list of 4 numbers [x1, y1, x2, y2]")
    vals = [float(v) for v in bbox]
    if vals[2] <= vals[0] or vals[3] <= vals[1]:
        raise ValueError("geometry.bbox must satisfy x2 > x1 and y2 > y1")
    return vals


class OCRResultResponse(BaseSchema):
    id: str
    bubble_id: str
    provider: str
    provider_version: str
    source_text: str
    detected_language: Optional[str] = None
    confidence: float
    orientation: str
    is_manual_edit: bool
    is_current: bool
    status: str
    created_at: datetime


class BubbleResponse(BaseSchema):
    id: str
    page_id: str
    panel_id: Optional[str] = None
    bubble_type: str
    geometry: Dict[str, Any]
    mask_path: Optional[str] = None
    reading_order: int
    speaker_id: Optional[str] = None
    confidence: float
    status: str
    is_manual: bool
    order_locked: bool
    low_confidence: bool = False
    ocr_invalidated: bool = False
    current_ocr: Optional[OCRResultResponse] = None
    ocr_history_count: int = 0
    created_at: datetime
    updated_at: datetime


class PageBubblesResponse(BaseModel):
    page_id: str
    detected_source_language: Optional[str] = None
    low_confidence_threshold: float
    total_count: int
    needs_review_count: int
    bubbles: List[BubbleResponse]


class BubbleCreateRequest(BaseModel):
    geometry: Dict[str, Any]
    bubble_type: BubbleTypeLiteral = "speech"
    reading_order: Optional[int] = Field(None, ge=1)
    run_ocr: bool = False
    source_text: Optional[str] = None

    @field_validator("geometry")
    @classmethod
    def check_geometry(cls, v: Dict[str, Any]) -> Dict[str, Any]:
        _validate_bbox(v.get("bbox"))
        return v


class BubbleUpdateRequest(BaseModel):
    geometry: Optional[Dict[str, Any]] = None
    bubble_type: Optional[BubbleTypeLiteral] = None
    reading_order: Optional[int] = Field(None, ge=1)
    order_locked: Optional[bool] = None
    status: Optional[str] = None

    @field_validator("geometry")
    @classmethod
    def check_geometry(cls, v: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
        if v is not None:
            _validate_bbox(v.get("bbox"))
        return v


class BubbleOCRUpdateRequest(BaseModel):
    source_text: str
    detected_language: Optional[str] = Field(None, max_length=10)
    orientation: Optional[OrientationLiteral] = None


class BubbleReorderItem(BaseModel):
    bubble_id: str
    reading_order: int = Field(..., ge=1)


class BubbleReorderRequest(BaseModel):
    orders: List[BubbleReorderItem]

