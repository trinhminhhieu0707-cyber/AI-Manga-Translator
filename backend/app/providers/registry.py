"""
Simple explicit Provider Registry (Spec v3 Section 5.2). No DI framework.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from app.config import Settings, get_settings
from app.providers.base import DetectionProvider, OCRProvider, ProviderError
from app.providers.detection.rtdetr_onnx import OgkaluRTDetrOnnxProvider
from app.providers.ocr.manga_ocr_onnx import MangaOcrOnnxProvider
from app.providers.ocr.rapidocr_stub import RapidOCRStubProvider


class ProviderRegistry:
    def __init__(self) -> None:
        self._detection: Dict[str, DetectionProvider] = {}
        self._ocr: Dict[str, OCRProvider] = {}
        self.default_detection_name: Optional[str] = None
        self.default_ocr_by_lang: Dict[str, str] = {}

    def register_detection(self, provider: DetectionProvider, default: bool = False) -> None:
        self._detection[provider.name] = provider
        if default or self.default_detection_name is None:
            self.default_detection_name = provider.name

    def register_ocr(self, provider: OCRProvider, default_langs: Optional[List[str]] = None) -> None:
        self._ocr[provider.name] = provider
        langs = default_langs if default_langs is not None else provider.supported_languages
        for lang in langs:
            if lang not in self.default_ocr_by_lang or provider.status == "IMPLEMENTED":
                self.default_ocr_by_lang[lang] = provider.name

    def get_detection(self, name: Optional[str] = None) -> DetectionProvider:
        target = name or self.default_detection_name
        if not target or target not in self._detection:
            raise ProviderError(f"Detection provider '{target}' is not registered.")
        return self._detection[target]

    def get_ocr(self, name: Optional[str] = None) -> OCRProvider:
        if not name:
            return self.get_ocr_for_language("ja")
        if name not in self._ocr:
            raise ProviderError(f"OCR provider '{name}' is not registered.")
        return self._ocr[name]

    def get_ocr_for_language(self, lang: str) -> OCRProvider:
        lang_key = (lang or "ja").lower()
        provider_name = self.default_ocr_by_lang.get(lang_key)
        if not provider_name or provider_name not in self._ocr:
            raise ProviderError(
                f"No OCR provider registered for source language '{lang_key}'."
            )
        return self._ocr[provider_name]

    def list_all(self) -> List[Dict[str, Any]]:
        items: List[Dict[str, Any]] = []
        for p in self._detection.values():
            items.append(p.info())
        for p in self._ocr.values():
            items.append(p.info())
        return items

    @classmethod
    def build_default(cls, settings: Optional[Settings] = None) -> "ProviderRegistry":
        settings = settings or get_settings()
        reg = cls()

        det_dir = settings.MODELS_ROOT / "detection" / "ogkalu-comic-text-and-bubble-detector"
        det_provider = OgkaluRTDetrOnnxProvider(
            model_dir=det_dir,
            model_filename=settings.resolve_detection_model_filename(),
            conf_threshold=settings.DETECTION_CONFIDENCE_THRESHOLD,
            input_size=settings.DETECTION_INPUT_SIZE,
            intra_op_num_threads=settings.ORT_INTRA_OP_THREADS,
            inter_op_num_threads=settings.ORT_INTER_OP_THREADS,
        )
        reg.register_detection(det_provider, default=True)

        ocr_dir = settings.MODELS_ROOT / "ocr" / "mayocream-manga-ocr-onnx"
        ja_provider = MangaOcrOnnxProvider(
            model_dir=ocr_dir,
            intra_op_num_threads=settings.ORT_INTRA_OP_THREADS,
            inter_op_num_threads=settings.ORT_INTER_OP_THREADS,
        )
        reg.register_ocr(ja_provider, default_langs=["ja"])

        # Deferred languages explicitly registered as NOT_IMPLEMENTED
        reg.register_ocr(RapidOCRStubProvider("zh", "Chinese"), default_langs=["zh"])
        reg.register_ocr(RapidOCRStubProvider("ko", "Korean"), default_langs=["ko"])
        reg.register_ocr(RapidOCRStubProvider("en", "English"), default_langs=["en"])

        return reg


_DEFAULT_REGISTRY: Optional[ProviderRegistry] = None


def get_provider_registry(settings: Optional[Settings] = None) -> ProviderRegistry:
    global _DEFAULT_REGISTRY
    if _DEFAULT_REGISTRY is None:
        _DEFAULT_REGISTRY = ProviderRegistry.build_default(settings)
    return _DEFAULT_REGISTRY

