from functools import lru_cache
from pathlib import Path
from typing import List
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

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
    LOW_CONFIDENCE_THRESHOLD: float = 0.88            # Provisional; calibrated on synthetic M2a eval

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

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


@lru_cache()
def get_settings() -> Settings:
    return Settings()

