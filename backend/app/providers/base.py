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

