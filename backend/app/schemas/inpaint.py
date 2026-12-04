from datetime import datetime
from typing import List, Literal, Optional
from pydantic import BaseModel, Field

from app.schemas.bubble import BubbleTypeLiteral
from app.schemas.common import BaseSchema


InpaintMethodLiteral = Literal[
    "auto",
    "solid_fill",
    "opencv_telea",
    "opencv_ns",
    "lama",
]


class InpaintJobRequest(BaseModel):
    bubble_ids: Optional[List[str]] = Field(
        None,
        description="Optional explicit bubble IDs on the page. Null targets all eligible page bubbles.",
    )
    include_types: List[BubbleTypeLiteral] = Field(
        default_factory=lambda: ["speech", "narration"],
        description="Bubble types included when running by page/chapter (ignored when bubble_ids is explicitly set unless validating).",
    )
    dilate_px: Optional[int] = Field(
        None,
        ge=0,
        le=32,
        description="Optional mask dilation radius in pixels (defaults to INPAINT_DEFAULT_DILATE_PX).",
    )
    method: InpaintMethodLiteral = Field(
        "auto",
        description="Inpainting method: auto | solid_fill | opencv_telea | opencv_ns | lama.",
    )
    provider: Optional[str] = Field(
        None,
        description="Optional override inpainting provider name ('opencv_inpaint' or 'lama_onnx').",
    )
    force: bool = Field(
        False,
        description="Force re-inpainting bypassing input_hash cache.",
    )
    allow_high_risk: bool = Field(
        False,
        description="Allow processing high-risk regions (e.g. complex_bg without bubble_bbox) when confirmed by user.",
    )


class InpaintChapterJobRequest(BaseModel):
    include_types: List[BubbleTypeLiteral] = Field(
        default_factory=lambda: ["speech", "narration"],
        description="Bubble types included across all pages of the chapter.",
    )
    dilate_px: Optional[int] = Field(
        None,
        ge=0,
        le=32,
    )
    method: InpaintMethodLiteral = "auto"
    provider: Optional[str] = None
    force: bool = False
    allow_high_risk: bool = False


class BubbleInpaintResultResponse(BaseModel):
    bubble_id: str
    bubble_type: str
    region_class: str
    method_used: str
    quality_flag: str  # 'ok' | 'needs_review' | 'failed' | 'undone'
    reason: Optional[str] = None
    ring_std: float = 0.0
    ring_mad: float = 0.0
    raw_ring_std: float = 0.0
    raw_dominant_ratio: float = 1.0
    ring_trimmed_ratio: float = 0.0
    ellipse_applied: bool = False
    dominant_ratio: float = 1.0
    edge_density: float = 0.0
    dilate_px: int = 0
    mask_pixel_count: int = 0
    mask_bbox_ratio: float = 0.0
    border_preserved_ratio: Optional[float] = None
    panel_preserved_ratio: Optional[float] = None
    residual_dark_px: Optional[int] = None
    residual_roi_px: Optional[int] = None
    residual_text_ratio: Optional[float] = None
    interior_method: str = "none"
    skipped_for_risk: bool = False
    reverted_due_to_risk: bool = False
    risk_reasons: List[str] = Field(default_factory=list)
    undone: bool = False
    duration_ms: float = 0.0
    inpainted: bool = True
    used_fallback_rect: bool = False
    error: Optional[str] = None


class PageInpaintInfoResponse(BaseSchema):
    page_id: str
    status: str  # 'none' | 'active' | 'invalidated' | 'restored'
    invalidated: bool = False
    has_inpainted: bool = False
    has_mask: bool = False
    active_version: Optional[int] = None
    versions_kept: int = 0
    max_versions: int = 3
    inpainted_url: Optional[str] = None
    mask_url: Optional[str] = None
    inpainted_checksum: Optional[str] = None
    mask_checksum: Optional[str] = None
    provider: Optional[str] = None
    provider_version: Optional[str] = None
    method: Optional[str] = None
    dilate_px: Optional[int] = None
    include_types: List[str] = Field(default_factory=list)
    input_hash: Optional[str] = None
    total_duration_ms: Optional[float] = None
    inpainted_count: int = 0
    needs_review_count: int = 0
    ignored_skipped_ids: List[str] = Field(default_factory=list)
    excluded_type_skipped_ids: List[str] = Field(default_factory=list)
    risk_skipped_ids: List[str] = Field(default_factory=list)
    risk_skipped_count: int = 0
    undone_bubble_ids: List[str] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)
    bubbles: List[BubbleInpaintResultResponse] = Field(default_factory=list)
    updated_at: Optional[datetime] = None


class InpaintRestoreRequest(BaseModel):
    purge_files: bool = Field(
        False,
        description="Keep historical files on disk by default (status='restored'); set True to delete physical files too.",
    )
