from functools import lru_cache
from pathlib import Path
from typing import Any, List, Optional
from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.engines.review_flags import DEFAULT_OCR_PUNCTUATION_ONLY_CHARS

BACKEND_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_MODELS_ROOT = REPO_ROOT / "models"


class Settings(BaseSettings):
    PROJECT_NAME: str = "AI Comic Translator"
    VERSION: str = "0.2.0"
    ENV: str = "development"
    LOG_LEVEL: str = "INFO"

    # Server binding
    HOST: str = "127.0.0.1"
    PORT: int = 8000

    # CORS origins
    CORS_ORIGINS: List[str] = [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:3000",
        "http://127.0.0.1:3000",
    ]

    # Database
    DATABASE_URL: str = "sqlite:///./comic_translator.db"

    # Storage & Models paths
    STORAGE_ROOT: Path = Path("./storage")
    MODELS_ROOT: Path = DEFAULT_MODELS_ROOT

    # Upload restrictions
    MAX_FILE_SIZE_BYTES: int = 50 * 1024 * 1024       # 50 MB per file
    MAX_REQUEST_SIZE_BYTES: int = 200 * 1024 * 1024   # 200 MB per batch
    MAX_FILES_PER_REQUEST: int = 100
    # Webtoon chapters can exceed 10,000px height (e.g. 2000 x 20,000 = 40MP or 2500 x 50,000 = 125MP).
    # Default Pillow MAX_IMAGE_PIXELS is ~89M. We set to 250M to safely accept webtoons while protecting against bombs.
    MAX_IMAGE_PIXELS: int = 250_000_000
    CHUNK_SIZE_BYTES: int = 64 * 1024                 # 64 KB streaming buffer

    # Imaging & Thumbnails
    THUMBNAIL_MAX_EDGE: int = 480                     # max px for thumbnail long edge

    # M2a AI Pipeline & Providers (CPU-first ONNX)
    DEFAULT_SOURCE_LANGUAGE: str = "ja"               # M2 default ('auto' is experimental)
    DETECTION_PROVIDER: str = "ogkalu_rtdetr_onnx"
    DETECTION_MODEL_VARIANT: str = "fp32"             # fp32 | int8 | v4-s_int8
    DETECTION_MODEL_FILENAME: str = "detector.onnx"   # Explicit override if set differently
    DETECTION_CONFIDENCE_THRESHOLD: float = 0.35
    DETECTION_INPUT_SIZE: int = 640
    OCR_PROVIDER_JA: str = "manga_ocr_onnx"
    OCR_PROVIDER_EN: str = "rapidocr_en"
    OCR_PUNCTUATION_ONLY_CHARS: str = DEFAULT_OCR_PUNCTUATION_ONLY_CHARS
    LOW_OCR_CONFIDENCE_THRESHOLD: float = 0.88        # Legacy fallback; compared ONLY against OCR confidence
    LOW_OCR_CONFIDENCE_THRESHOLD_JA: float = 0.88     # Provisional for manga_ocr_onnx
    LOW_OCR_CONFIDENCE_THRESHOLD_EN: float = 0.78     # Provisional for rapidocr_en (calibrate with eval_ocr_en.py)
    OCR_EN_MODE: str = "det_rec"                      # det_rec | rec_only_lines
    OCR_EN_INVERT_DARK_BG_THRESHOLD: float = 115.0    # Mean luminance below which dark-bg crops are inverted
    OCR_EN_UPSCALE_MIN_HEIGHT_PX: int = 48            # Upscale crops shorter than this before OCR
    OCR_EN_UPSCALE_TARGET_HEIGHT_PX: int = 80         # Target height when upscaling small crops
    OCR_EN_CROP_PAD_PX: int = 10                      # White border padding around crop
    OCR_EN_JOIN_HYPHENATED_WORDS: bool = False        # Join trailing '-' across line breaks (can misjoin WELL-KNOWN)
    OCR_EN_SPLIT_LONG_SPACELESS_RUNS: bool = False    # Optional wordsegment split for long spaceless ASCII runs
    OCR_EN_LONG_SPACELESS_MIN_LEN: int = 16           # Minimum spaceless run length before wordsegment applies
    LOW_DETECTION_SCORE_THRESHOLD: float = 0.50       # Compared ONLY against detector score
    LOW_RESOLUTION_LONG_EDGE_THRESHOLD: int = 800     # Warn if max(width, height) < threshold
    ENABLE_XY_CUT_PANEL_SPLIT: bool = True            # Non-AI recursive XY-cut panel grouping
    PANEL_MIN_SIZE_PX: int = 80
    PANEL_GUTTER_MIN_WIDTH_PX: int = 8                 # Upper bound for relative gutter min width
    PANEL_GUTTER_MIN_WIDTH_RATIO: float = 0.005        # Relative min gutter width (5 per mille of image edge)
    PANEL_GUTTER_MIN_PX_FLOOR: int = 3                 # Lower bound for relative gutter min width
    PANEL_WHITE_THRESHOLD: int = 240
    PANEL_BLACK_THRESHOLD: int = 25
    PANEL_GUTTER_MAX_STD: float = 14.0
    PANEL_GUTTER_RATIO: float = 0.96
    ENABLE_RELAXED_PANEL_SPLIT: bool = False           # Strict-only by default; bubble bbox exclusion replaces 0.85 blur
    PANEL_RELAXED_GUTTER_RATIO: float = 0.93           # Narrow relaxed threshold if explicitly enabled
    PANEL_RELAXED_MIN_CONTIGUOUS_RATIO: float = 0.70   # Required unbroken run ratio if relaxed is enabled

    def resolve_detection_model_filename(self) -> str:
        variant_map = {
            "fp32": "detector.onnx",
            "int8": "detector_int8.onnx",
            "v4-s_int8": "detector-v4-s_int8.onnx",
            "v4_int8": "detector-v4-s_int8.onnx",
        }
        if self.DETECTION_MODEL_FILENAME and self.DETECTION_MODEL_FILENAME != "detector.onnx":
            return self.DETECTION_MODEL_FILENAME
        key = (self.DETECTION_MODEL_VARIANT or "fp32").strip().lower()
        return variant_map.get(key, "detector.onnx")
    ORT_INTRA_OP_THREADS: int = 4
    ORT_INTER_OP_THREADS: int = 1
    UNLOAD_DETECTOR_BEFORE_OCR: bool = False          # Optional RAM-saving mode for low-RAM machines

    # Tiling for long webtoons
    TILE_TRIGGER_HEIGHT: int = 2048
    TILE_HEIGHT: int = 1280
    TILE_OVERLAP: int = 320

    # Worker & Reaper & WebSocket
    WORKER_TIMEOUT_SECONDS: int = 120                 # Timeout before marking abandoned job as failed (>=60s)
    WORKER_HEARTBEAT_INTERVAL_SECONDS: float = 3.0    # Heartbeat thread cadence (every 3s)
    REAPER_INTERVAL_SECONDS: int = 30                 # Reaper background check cadence
    WS_POLL_INTERVAL_SECONDS: float = 0.5             # WebSocket DB polling cadence

    # M3a Mask Generation & Inpainting (CPU-first OpenCV; thresholds configurable via .env)
    INPAINT_PROVIDER: str = "opencv_inpaint"          # opencv_inpaint | lama_onnx (NOT_IMPLEMENTED in M3a)
    INPAINT_DEFAULT_METHOD: str = "auto"              # auto | solid_fill | opencv_telea | opencv_ns | lama
    INPAINT_DEFAULT_DILATE_PX: int = 4                # Mask dilation inside safe bubble interior
    INPAINT_BUBBLE_BORDER_INSET_PX: int = 3           # Inset inside bubble_bbox to protect bubble outline
    INPAINT_FEATHER_PX: int = 2                       # Edge blend width strictly within affected region
    INPAINT_CROP_CONTEXT_PX: int = 32                 # Surrounding context padding around bubble bbox
    INPAINT_MAX_ASSET_VERSIONS: int = 3               # Keep at most N inpainted/mask versions per page
    INPAINT_RING_OUTER_PX: int = 6                    # Outer sampling ring width around text mask
    INPAINT_UNIFORM_WHITE_MIN_LUMA: float = 232.0     # Min median luminance for uniform_white
    INPAINT_UNIFORM_MAX_STD: float = 10.0             # Max inlier std for uniform_white/uniform_solid
    INPAINT_UNIFORM_MAX_MAD: float = 8.0              # Max scaled MAD for uniform_white/uniform_solid
    INPAINT_UNIFORM_MIN_DOMINANT_RATIO: float = 0.88  # Min ring pixel ratio matching median color
    INPAINT_UNIFORM_DOMINANT_TOL: int = 12            # Per-channel delta tolerance for inliers & dominant_ratio
    INPAINT_SIMPLE_MAX_STD: float = 28.0              # Max MAD/std for simple_gradient before complex_bg
    INPAINT_SIMPLE_MIN_DOMINANT_RATIO: float = 0.15   # Min dominant_ratio for simple_gradient (allows smooth gradients)
    INPAINT_COMPLEX_MIN_EDGE_DENSITY: float = 0.14    # Interior ring edge/halftone ratio flagging complex_bg
    INPAINT_ELLIPSE_CORNER_TOL: int = 24              # Delta threshold to detect exterior artwork in oval corners
    INPAINT_ELLIPSE_CORNER_MIN_MISMATCH: float = 0.10 # Min mismatched corner fraction to switch to ellipse body
    INPAINT_BORDER_WALL_DELTA: int = 28               # Color diff vs seed median identifying bubble border stroke
    INPAINT_BORDER_WALL_PRE_MIN_DOM: float = 0.78     # Only strip perimeter wall if unmasked body dom >= threshold
    INPAINT_BORDER_WALL_MAX_FRACTION: float = 0.25    # Max fraction of body perimeter wall can strip (blocks halftone abuse)
    INPAINT_MAX_RING_TRIM_FRACTION: float = 0.50      # Initial starting threshold calibrated on 3 sample pages (max trim 45% on tr.webp); flag needs_review if exceeded
    INPAINT_RING_EDGE_LAPLACIAN_THRESH: int = 25      # Laplacian magnitude threshold for interior edge_density
    INPAINT_MASK_MIN_COMPONENT_AREA: int = 2          # Keep furigana & punctuation (..., !!, ?); drop 1px specks
    INPAINT_SOLID_FALLBACK_INSET_RATIO: float = 0.10  # Uniform-only fallback inset ratio inside text_region
    INPAINT_NO_BUBBLE_MAX_DILATE_PX: int = 2          # Narrower dilation cap when bubble_bbox is absent
    INPAINT_BUBBLE_INTERIOR_INSET_PX: int = 3         # Flood-fill bubble interior inset (>= 3px) protecting outline
    INPAINT_MAX_MASK_BBOX_RATIO_NO_BUBBLE: float = 0.55  # Max mask/bbox ratio before flagging high risk (no bubble_bbox)
    INPAINT_MAX_MASK_BBOX_RATIO_BUBBLE: float = 0.62     # Max mask/bbox ratio before flagging high risk (with bubble_bbox)
    INPAINT_POST_BORDER_LOSS_MAX_RATIO: float = 0.10  # Revert & flag if structural dark border/panel line loss exceeds ratio
    INPAINT_SKIP_HIGH_RISK_IN_AUTO: bool = True       # Skip high-risk regions automatically unless user explicitly confirms
    INPAINT_MANUAL_BUBBLE_MIN_OVERLAP_RATIO: float = 0.50  # Ngưỡng khởi điểm: tâm bbox mới trong bubble_bbox cũ VÀ phần giao >= 50% diện tích mới mới giữ liên kết bóng
    INPAINT_ENCLOSED_SEARCH_MIN_PAD_PX: int = 16      # Ngưỡng khởi điểm (px): vùng đệm tối thiểu tìm viền bóng khi Layer 2 khôi phục bubble_bbox bị thiếu
    INPAINT_ENCLOSED_SEARCH_MAX_PAD_PX: int = 36      # Ngưỡng khởi điểm (px): vùng đệm tối đa tìm viền bóng khi Layer 2 khôi phục bubble_bbox bị thiếu
    INPAINT_ENCLOSED_MIN_BBOX_COVERAGE: float = 0.60  # Ngưỡng khởi điểm: ruột bóng khôi phục Layer 2 phải phủ >= 60% bbox chữ
    INPAINT_REATTACH_MIN_IOU: float = 0.25            # Ngưỡng khởi điểm: IoU tối thiểu để Gắn lại bóng thoại khớp khung speech/narration vào kết quả nhận diện

    # M3b Text-free / Unknown Suggestion Heuristics (configurable, language-agnostic; NEVER auto-mutates)
    SUGGESTION_ENABLED: bool = True
    SUGGESTION_MIN_OCR_CONFIDENCE: float = 0.85
    SUGGESTION_MIN_TEXT_LENGTH: int = 3
    SUGGESTION_MAX_TEXT_LENGTH: int = 220
    SUGGESTION_MIN_LETTER_COUNT: int = 2
    SUGGESTION_MIN_LETTER_RATIO: float = 0.45
    SUGGESTION_MAX_DIGIT_RATIO: float = 0.50
    SUGGESTION_REJECT_SINGLE_ALLCAPS_TOKEN: bool = True
    SUGGESTION_EDGE_MARGIN_RATIO: float = 0.03
    SUGGESTION_EDGE_MARGIN_MIN_PX: int = 16
    SUGGESTION_EDGE_MARGIN_MAX_PX: int = 80
    SUGGESTION_DEFAULT_TARGET_TYPE: str = "narration"  # narration | speech
    SUGGESTION_LABEL: str = "Có thể là lời dẫn/thoại"
    SUGGESTION_EXCLUDE_PATTERNS: List[str] = Field(
        default_factory=lambda: [
            r"https?://\S+",
            r"\bwww\.[a-z0-9-]+(?:\.[a-z0-9-]+)+\b",
            r"\b[a-z0-9-]{2,}\.(?:com|net|org|io|me|jp|kr|cn|vn|info|biz|tv|cc|co|gg|xyz)\b",
            r"(?:^|\s)@[a-z0-9_]{2,}\b",
            r"\b(?:ch(?:apter)?|ep(?:isode)?|vol(?:ume)?|part|page|pg)\.?\s*#?\d+\b",
            r"^\s*p\.?\s*\d{1,4}\s*$",
            r"^\s*[-—~•·*\[\]()]*\s*\d{1,4}\s*[-—~•·*\[\]()]*\s*$",
            r"^(?:第?\s*\d+\s*[話章巻回部頁]|(?:chương|hồi|tập|trang)\s*#?\s*\d+|제\s*\d+\s*[화장권])(?:\b|$)",
            r"\b\d+\s*/\s*\d+\b",
            r"\b(?:scan(?:lation|s)?|translat(?:ed|ion|or)|typeset(?:ter|ting)?|clean(?:er|ing)?|redraw(?:er|ing)?|proofread(?:er)?|credit|raws?|watermark|repost)\b",
            r"(?:^|\s)(?:tl|ts|pr|cl|rd|ed)\s*[:/]",
            r"\b(?:nhóm dịch|dịch giả|biên tập|nguồn|tải tại)\b",
            r"[©®™]",
        ]
    )

    @field_validator("SUGGESTION_EXCLUDE_PATTERNS", mode="before")
    @classmethod
    def parse_exclude_patterns(cls, value: Any) -> List[str]:
        if isinstance(value, str):
            stripped = value.strip()
            if stripped.startswith("["):
                import json
                return [str(x) for x in json.loads(stripped)]
            return [item.strip() for item in stripped.split("||") if item.strip()]
        return [str(x) for x in value]

    @field_validator("SUGGESTION_DEFAULT_TARGET_TYPE")
    @classmethod
    def validate_suggestion_target_type(cls, value: str) -> str:
        norm = (value or "narration").strip().lower()
        return norm if norm in ("speech", "narration") else "narration"

    def resolve_low_ocr_threshold(self, ocr_provider: Optional[str]) -> float:
        """Resolve per-provider OCR confidence threshold.

        Uses the provider that actually produced the OCRResult (e.g.
        'rapidocr_en' vs 'manga_ocr_onnx'), never the project's current
        source_language, so existing results keep their proper flag semantics
        even if the user later switches project language.
        """
        prov = (ocr_provider or "").strip().lower()
        if prov == "rapidocr_en" or prov.startswith("rapidocr_"):
            return float(self.LOW_OCR_CONFIDENCE_THRESHOLD_EN)
        if prov == "manga_ocr_onnx":
            return float(self.LOW_OCR_CONFIDENCE_THRESHOLD_JA)
        return float(self.LOW_OCR_CONFIDENCE_THRESHOLD)

    # M4 Context-Aware LLM Translation (API-based; text-only; key stored in OS keyring)
    TRANSLATION_PROVIDER: str = "gemini"
    TRANSLATION_DEFAULT_MODEL_GEMINI: str = "gemini-3.5-flash-lite"
    TRANSLATION_FALLBACK_MODELS_GEMINI: List[str] = Field(
        default_factory=lambda: ["gemini-3.5-flash-lite", "gemini-3.8-flash"]
    )
    TRANSLATION_THINKING_LEVEL: str = "minimal"      # minimal | low | medium | high
    TRANSLATION_PROMPT_VERSION: str = "m4_v1"
    TRANSLATION_CONTEXT_WINDOW_PAGES: int = 2
    TRANSLATION_MAX_CONTEXT_INPUT_TOKENS: int = 6000
    TRANSLATION_BATCH_SIZE: int = 25
    TRANSLATION_MAX_RETRIES: int = 2
    TRANSLATION_MAX_CONCURRENT_REQUESTS: int = 1
    TRANSLATION_RATE_LIMIT_MAX_BACKOFF_SECONDS: float = 32.0
    TRANSLATION_KEYRING_SERVICE: str = "ai-comic-translator"
    TRANSLATION_DEFAULT_PRICING_INPUT_PER_1M: float = 0.30
    TRANSLATION_DEFAULT_PRICING_OUTPUT_PER_1M: float = 2.50

    @field_validator("TRANSLATION_FALLBACK_MODELS_GEMINI", mode="before")
    @classmethod
    def parse_translation_fallback_models(cls, value: Any) -> List[str]:
        if isinstance(value, str):
            stripped = value.strip()
            if stripped.startswith("["):
                import json
                return [str(x) for x in json.loads(stripped)]
            return [item.strip() for item in stripped.split(",") if item.strip()]
        return [str(x) for x in value]

    model_config = SettingsConfigDict(
        env_file=str(BACKEND_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )


@lru_cache()
def get_settings() -> Settings:
    return Settings()

