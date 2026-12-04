"""
Minimal provider contracts for AI Comic Translator (Spec v3, Section 5.2).

No DI framework. Every provider explicitly declares:
- name, version, capabilities, supported_languages, requires_gpu, license, status
- healthcheck() reporting readiness and missing local model files
- lazy model loading (never loads weights on module import)
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Dict, List, Literal, Optional, Tuple
from PIL import Image


ProviderStatus = Literal["IMPLEMENTED", "NOT_IMPLEMENTED"]
ProviderType = Literal["detection", "ocr", "inpainting", "translation"]


@dataclass
class Region:
    bbox: Tuple[float, float, float, float]  # (x1, y1, x2, y2) in image pixels
    region_type: str  # e.g. 'bubble', 'text_bubble', 'text_free', 'speech', 'unknown'
    score: float
    polygon: Optional[List[List[float]]] = None
    mask: Optional[Any] = None  # Reserved for M3
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class OCRResultData:
    text: str
    lang: Optional[str]
    confidence: float
    orientation: str = "unknown"  # 'vertical' | 'horizontal' | 'unknown'
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class ProviderHealth:
    healthy: bool
    model_downloaded: bool
    loaded: bool
    message: str
    details: Dict[str, Any] = field(default_factory=dict)


class ProviderError(RuntimeError):
    """Base error raised by providers with human-readable action hints."""


class ModelNotDownloadedError(ProviderError):
    """Raised when required local model weights have not been downloaded yet."""


class ProviderNotImplementedError(ProviderError):
    """Raised when invoking a provider declared as NOT_IMPLEMENTED."""


class BaseProvider(ABC):
    provider_type: ProviderType
    name: str
    version: str
    capabilities: List[str]
    supported_languages: List[str]
    requires_gpu: bool = False
    license: str = "Unknown"
    status: ProviderStatus = "NOT_IMPLEMENTED"

    @abstractmethod
    def is_loaded(self) -> bool:
        """Return True if model weights are currently loaded in memory."""

    @abstractmethod
    def unload(self) -> None:
        """Release loaded model weights from memory."""

    @abstractmethod
    def healthcheck(self) -> ProviderHealth:
        """Check whether the provider is implemented, weights exist locally, and runtime deps work."""

    def info(self) -> Dict[str, Any]:
        health = self.healthcheck()
        return {
            "provider_type": self.provider_type,
            "name": self.name,
            "version": self.version,
            "capabilities": list(self.capabilities),
            "supported_languages": list(self.supported_languages),
            "requires_gpu": self.requires_gpu,
            "license": self.license,
            "status": self.status,
            "healthy": health.healthy,
            "model_downloaded": health.model_downloaded,
            "loaded": health.loaded,
            "message": health.message,
            "details": health.details,
        }


class DetectionProvider(BaseProvider):
    provider_type: ProviderType = "detection"

    @abstractmethod
    def detect(self, image: Image.Image) -> List[Region]:
        """Detect text/bubble regions in the given RGB image."""


class OCRProvider(BaseProvider):
    provider_type: ProviderType = "ocr"

    @abstractmethod
    def recognize(self, crop: Image.Image, lang_hint: str = "ja") -> OCRResultData:
        """Recognize text inside a cropped image region."""


class InpaintProvider(BaseProvider):
    provider_type: ProviderType = "inpainting"

    @abstractmethod
    def inpaint(
        self,
        image: Image.Image,
        mask: Image.Image,
        *,
        method: str = "auto",
        fill_color: Optional[Tuple[int, int, int]] = None,
    ) -> Image.Image:
        """Inpaint masked region(s) of an RGB crop and return an RGB image of identical dimensions."""


@dataclass
class TranslationBubbleInput:
    """Single bubble item sent to a TranslationProvider using short_id (never raw UUID)."""

    short_id: str
    reading_order: int
    bubble_type: str
    source_text: str
    panel_id: Optional[str] = None
    rel_box: Optional[Tuple[float, float, float, float]] = None  # (x_pct, y_pct, w_pct, h_pct)


@dataclass
class TranslationRequest:
    system_instruction: str
    user_prompt: str
    items: List[TranslationBubbleInput]
    source_language: str
    target_language: str
    model_name: str
    thinking_level: str = "minimal"
    temperature: float = 0.2
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class TranslationItemResult:
    short_id: str
    translated_text: str
    order_suspect: bool = False
    notes: Optional[str] = None


@dataclass
class TranslationResponse:
    raw_text: str
    items: List[TranslationItemResult]
    provider: str
    model_name: str
    input_tokens: Optional[int] = None
    output_tokens: Optional[int] = None
    finish_reason: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)


class TranslationProviderError(ProviderError):
    """Structured error from external translation API (never contains raw secrets)."""

    def __init__(
        self,
        message: str,
        *,
        error_code: str = "provider_error",
        retryable: bool = False,
    ) -> None:
        super().__init__(message)
        self.error_code = error_code
        self.retryable = retryable


class TranslationProvider(BaseProvider):
    provider_type: ProviderType = "translation"
    secret_reference: str = ""

    @abstractmethod
    def translate(self, request: TranslationRequest) -> TranslationResponse:
        """Translate a batch of bubbles using the configured LLM."""

    @abstractmethod
    def list_models(self) -> List[str]:
        """Return available model names (from API when configured, or fallback list)."""

    @abstractmethod
    def test_connection(self, model_name: Optional[str] = None) -> Tuple[bool, str]:
        """Verify API key and connectivity without exposing the key."""

