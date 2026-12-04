import math
from datetime import datetime
from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, Field, field_validator

from app.schemas.common import BaseSchema


BubbleTypeLiteral = Literal["speech", "sfx", "narration", "unknown"]
OrientationLiteral = Literal["vertical", "horizontal", "unknown"]
MIN_BBOX_SIZE_PX = 8.0


def _validate_bbox(bbox: Any) -> List[float]:
    if not isinstance(bbox, (list, tuple)) or len(bbox) != 4:
        raise ValueError("geometry.bbox must be a list of 4 numbers [x1, y1, x2, y2]")
    vals = [float(v) for v in bbox]
    if not all(math.isfinite(v) for v in vals):
        raise ValueError("geometry.bbox coordinates must be finite numbers")
    if vals[2] <= vals[0] or vals[3] <= vals[1]:
        raise ValueError("geometry.bbox must satisfy x2 > x1 and y2 > y1")
    if (vals[2] - vals[0]) < MIN_BBOX_SIZE_PX or (vals[3] - vals[1]) < MIN_BBOX_SIZE_PX:
        raise ValueError(f"geometry.bbox width and height must be at least {MIN_BBOX_SIZE_PX:g}px")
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
    is_ignored: bool = False
    low_confidence: bool = False
    needs_review: bool = False
    is_punctuation_only: bool = False
    review_reasons: List[str] = Field(default_factory=list)
    suggested_type: Optional[Literal["speech", "narration"]] = None
    suggestion_label: Optional[str] = None
    suggestion_dismissed: bool = False
    ocr_invalidated: bool = False
    current_ocr: Optional[OCRResultResponse] = None
    ocr_history_count: int = 0
    ocr_history: List[OCRResultResponse] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class PanelRegionResponse(BaseModel):
    panel_id: str
    order: int
    bbox: List[float]


class PageBubblesResponse(BaseModel):
    page_id: str
    project_source_language: Optional[str] = None
    detected_source_language: Optional[str] = None
    language_mismatch_warning: Optional[str] = None
    low_ocr_confidence_threshold: float
    low_detection_score_threshold: float
    low_resolution: bool = False
    low_resolution_warning: Optional[str] = None
    panel_split_used: bool = False
    panel_split_fallback: bool = False
    panel_split_reason: Optional[str] = None
    panel_split_confidence: Optional[str] = None
    panels: List[PanelRegionResponse] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)
    total_count: int
    needs_review_count: int
    punctuation_only_count: int = 0
    ignored_count: int = 0
    suggested_count: int = 0
    bubbles: List[BubbleResponse]


class BubbleCreateRequest(BaseModel):
    geometry: Dict[str, Any]
    bubble_type: BubbleTypeLiteral = "speech"
    reading_order: Optional[int] = Field(None, ge=1)
    run_ocr: bool = False
    source_text: Optional[str] = None
    is_ignored: bool = False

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
    is_ignored: Optional[bool] = None
    suggestion_dismissed: Optional[bool] = None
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


class BubbleBatchIgnoreRequest(BaseModel):
    bubble_ids: List[str] = Field(..., min_length=1)
    is_ignored: bool


class BubbleBatchTypeRequest(BaseModel):
    bubble_ids: List[str] = Field(..., min_length=1)
    bubble_type: BubbleTypeLiteral


class BubbleBatchReviewRequest(BaseModel):
    bubble_ids: List[str] = Field(..., min_length=1)
    reviewed: bool = True


class BubbleBatchReviewRequest(BaseModel):
    bubble_ids: List[str] = Field(..., min_length=1)
    reviewed: bool = True


class BubbleSuggestionActionRequest(BaseModel):
    action: Literal["accept", "dismiss"]
    bubble_ids: Optional[List[str]] = Field(
        None,
        description="Optional explicit bubble IDs on the page. When omitted with action='accept', targets all active suggestions.",
    )
    bubble_type: Optional[Literal["speech", "narration"]] = Field(
        None,
        description="Optional target type when accepting suggestions (defaults to SUGGESTION_DEFAULT_TARGET_TYPE).",
    )


class PageAttachBubblesResponse(BaseModel):
    page_id: str
    attached_count: int
    unmatched_count: int
    skipped_count: int
    attached_bubble_ids: List[str] = Field(default_factory=list)
    bubbles: List[BubbleResponse] = Field(default_factory=list)

