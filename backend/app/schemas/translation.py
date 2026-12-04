from datetime import datetime
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field, field_validator


class GlossaryEntryCreate(BaseModel):
    source_term: str = Field(..., min_length=1, max_length=255)
    target_term: str = Field(..., min_length=1, max_length=255)
    category: str = Field(default="term", pattern="^(character|term|sfx|other)$")
    is_locked: bool = False
    notes: Optional[str] = Field(default=None, max_length=2000)


class GlossaryEntryUpdate(BaseModel):
    source_term: Optional[str] = Field(default=None, min_length=1, max_length=255)
    target_term: Optional[str] = Field(default=None, min_length=1, max_length=255)
    category: Optional[str] = Field(default=None, pattern="^(character|term|sfx|other)$")
    is_locked: Optional[bool] = None
    notes: Optional[str] = Field(default=None, max_length=2000)


class GlossaryEntryResponse(BaseModel):
    id: str
    project_id: str
    source_term: str
    target_term: str
    category: str
    is_locked: bool
    notes: Optional[str]
    created_at: datetime
    updated_at: datetime


class GlossaryListResponse(BaseModel):
    items: List[GlossaryEntryResponse]
    total: int


class GlossaryImportRequest(BaseModel):
    csv_text: str = Field(..., min_length=1)


class GlossaryImportResponse(BaseModel):
    created: int
    updated: int
    skipped: int


class TranslationSettingsResponse(BaseModel):
    project_id: str
    source_language: str
    target_language: str
    character_notes: Optional[str]
    translation_style: str
    context_window_pages: int


class TranslationSettingsUpdate(BaseModel):
    character_notes: Optional[str] = Field(default=None, max_length=10000)
    translation_style: Optional[str] = Field(default=None, min_length=1, max_length=50)
    context_window_pages: Optional[int] = Field(default=None, ge=0, le=5)


class TranslatePageRequest(BaseModel):
    bubble_ids: Optional[List[str]] = None
    force: bool = False
    overwrite_manual: bool = False
    dry_run: bool = False
    provider: Optional[str] = None
    model_name: Optional[str] = None
    chapter_notes: Optional[str] = Field(default=None, max_length=5000)


class TranslateChapterRequest(BaseModel):
    force: bool = False
    overwrite_manual: bool = False
    provider: Optional[str] = None
    model_name: Optional[str] = None
    chapter_notes: Optional[str] = Field(default=None, max_length=5000)


class TranslationWarningItem(BaseModel):
    code: str
    message: str


class TranslationBubbleItemResponse(BaseModel):
    bubble_id: str
    reading_order: int
    bubble_type: str
    is_ignored: bool
    is_punctuation_only: bool
    ocr_result_id: Optional[str]
    source_text: str
    ocr_low_confidence: bool
    translation_id: Optional[str]
    translated_text: Optional[str]
    status: str  # 'untranslated' | 'draft' | 'reviewed' | 'approved' | 'stale' | 'ignored' | 'punctuation_passthrough'
    provider: Optional[str]
    model_name: Optional[str]
    prompt_version: Optional[str]
    is_manual_edit: bool
    warnings: List[TranslationWarningItem] = Field(default_factory=list)
    input_tokens: Optional[int] = None
    output_tokens: Optional[int] = None
    updated_at: Optional[datetime] = None


class PageTranslationsResponse(BaseModel):
    page_id: str
    target_language: str
    has_stale: bool
    stale_count: int
    untranslated_count: int
    items: List[TranslationBubbleItemResponse]


class TranslationUpdateRequest(BaseModel):
    translated_text: str = Field(..., max_length=10000)
    status: Optional[str] = Field(default="reviewed", pattern="^(draft|reviewed|approved)$")


class TranslationReviewBatchRequest(BaseModel):
    translation_ids: Optional[List[str]] = None
    status: str = Field(default="reviewed", pattern="^(reviewed|approved)$")


class TranslationReviewBatchResponse(BaseModel):
    updated_count: int
    tm_updated_count: int


class ChapterTranslateEstimateResponse(BaseModel):
    chapter_id: str
    provider: str
    model_name: str
    total_pages: int
    eligible_pages: int
    eligible_bubbles: int
    estimated_input_tokens: int
    estimated_output_tokens: int
    estimated_cost_usd: float
    assumptions: str


class TranslationDryRunResponse(BaseModel):
    page_id: str
    provider: str
    model_name: str
    eligible_bubbles: int
    batches: List[Dict[str, Any]]
    estimated_input_tokens: int
    estimated_output_tokens: int
    estimated_cost_usd: float


class TranslationProviderStatusItem(BaseModel):
    name: str
    status: str
    model_name: str
    available_models: List[str]
    key_configured: bool
    keyring_available: bool
    healthy: bool
    message: str
    privacy_acknowledged_at: Optional[datetime] = None
    privacy_notice: str


class TranslationProvidersResponse(BaseModel):
    default_provider: str
    providers: List[TranslationProviderStatusItem]


class TranslationProviderKeySaveRequest(BaseModel):
    provider: str = "gemini"
    api_key: Optional[str] = Field(default=None, min_length=1, max_length=512)
    model_name: Optional[str] = Field(default=None, min_length=1, max_length=120)
    acknowledge_privacy: Optional[bool] = None
    test_connection: bool = False

    @field_validator("provider")
    @classmethod
    def norm_provider(cls, v: str) -> str:
        return (v or "gemini").strip().lower()


class TranslationProviderKeySaveResponse(BaseModel):
    provider: str
    model_name: str
    key_configured: bool
    connection_ok: Optional[bool] = None
    message: str
    privacy_acknowledged_at: Optional[datetime] = None

