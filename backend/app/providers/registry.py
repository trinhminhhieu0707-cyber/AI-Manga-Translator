"""
Simple explicit Provider Registry (Spec v3 Section 5.2). No DI framework.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from app.config import Settings, get_settings
from app.providers.base import (
    DetectionProvider,
    InpaintProvider,
    OCRProvider,
    ProviderError,
    TranslationProvider,
)
from app.providers.detection.rtdetr_onnx import OgkaluRTDetrOnnxProvider
from app.providers.inpainting.lama_stub import LamaOnnxStubProvider
from app.providers.inpainting.opencv_inpaint import OpenCVInpaintProvider
from app.providers.ocr.manga_ocr_onnx import MangaOcrOnnxProvider
from app.providers.ocr.rapidocr_provider import RapidOcrEnProvider
from app.providers.ocr.rapidocr_stub import RapidOCRStubProvider
from app.providers.translation.gemini_provider import GeminiTranslationProvider
from app.providers.translation.stub_provider import TranslationStubProvider


class ProviderRegistry:
    def __init__(self) -> None:
        self._detection: Dict[str, DetectionProvider] = {}
        self._ocr: Dict[str, OCRProvider] = {}
        self._inpainting: Dict[str, InpaintProvider] = {}
        self._translation: Dict[str, TranslationProvider] = {}
        self.default_detection_name: Optional[str] = None
        self.default_ocr_by_lang: Dict[str, str] = {}
        self.default_inpainting_name: Optional[str] = None
        self.default_translation_name: Optional[str] = None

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
        for p in self._inpainting.values():
            items.append(p.info())
        for p in self._translation.values():
            items.append(p.info())
        return items

    def register_inpainting(self, provider: InpaintProvider, default: bool = False) -> None:
        self._inpainting[provider.name] = provider
        if default or self.default_inpainting_name is None:
            self.default_inpainting_name = provider.name

    def get_inpainting(self, name: Optional[str] = None) -> InpaintProvider:
        target = name or self.default_inpainting_name
        if not target or target not in self._inpainting:
            raise ProviderError(f"Inpainting provider '{target}' is not registered.")
        return self._inpainting[target]

    def register_translation(self, provider: TranslationProvider, default: bool = False) -> None:
        self._translation[provider.name] = provider
        if default or self.default_translation_name is None:
            self.default_translation_name = provider.name

    def get_translation(self, name: Optional[str] = None) -> TranslationProvider:
        target = name or self.default_translation_name
        if not target or target not in self._translation:
            raise ProviderError(f"Translation provider '{target}' is not registered.")
        return self._translation[target]

    def list_translation_providers(self) -> List[TranslationProvider]:
        return list(self._translation.values())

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

        # English OCR (RapidOCR PP-OCRv4 det + PP-OCRv3 English rec)
        rapidocr_en_dir = settings.MODELS_ROOT / "ocr" / "rapidocr-en"
        en_provider = RapidOcrEnProvider(
            model_dir=rapidocr_en_dir,
            mode=settings.OCR_EN_MODE,
            invert_dark_bg_threshold=settings.OCR_EN_INVERT_DARK_BG_THRESHOLD,
            upscale_min_height_px=settings.OCR_EN_UPSCALE_MIN_HEIGHT_PX,
            upscale_target_height_px=settings.OCR_EN_UPSCALE_TARGET_HEIGHT_PX,
            crop_pad_px=settings.OCR_EN_CROP_PAD_PX,
            join_hyphenated_words=settings.OCR_EN_JOIN_HYPHENATED_WORDS,
            split_long_spaceless_runs=settings.OCR_EN_SPLIT_LONG_SPACELESS_RUNS,
            long_spaceless_min_len=settings.OCR_EN_LONG_SPACELESS_MIN_LEN,
            intra_op_num_threads=settings.ORT_INTRA_OP_THREADS,
            inter_op_num_threads=settings.ORT_INTER_OP_THREADS,
        )
        reg.register_ocr(en_provider, default_langs=["en"])

        # Deferred languages explicitly registered as NOT_IMPLEMENTED
        reg.register_ocr(RapidOCRStubProvider("zh", "Chinese"), default_langs=["zh"])
        reg.register_ocr(RapidOCRStubProvider("ko", "Korean"), default_langs=["ko"])

        # M3 Inpainting providers
        reg.register_inpainting(OpenCVInpaintProvider(), default=True)
        reg.register_inpainting(
            LamaOnnxStubProvider(model_dir=settings.MODELS_ROOT / "inpainting" / "lama-onnx"),
            default=False,
        )

        # M4 Translation providers
        gemini_provider = GeminiTranslationProvider(
            default_model=settings.TRANSLATION_DEFAULT_MODEL_GEMINI,
            fallback_models=settings.TRANSLATION_FALLBACK_MODELS_GEMINI,
            thinking_level=settings.TRANSLATION_THINKING_LEVEL,
            keyring_service=settings.TRANSLATION_KEYRING_SERVICE,
            secret_reference="gemini_api_key",
            max_concurrent_requests=settings.TRANSLATION_MAX_CONCURRENT_REQUESTS,
            max_backoff_seconds=settings.TRANSLATION_RATE_LIMIT_MAX_BACKOFF_SECONDS,
        )
        reg.register_translation(
            gemini_provider,
            default=(settings.TRANSLATION_PROVIDER == "gemini"),
        )
        reg.register_translation(
            TranslationStubProvider("deepseek", "DeepSeek"),
            default=False,
        )

        return reg


_DEFAULT_REGISTRY: Optional[ProviderRegistry] = None


def get_provider_registry(settings: Optional[Settings] = None) -> ProviderRegistry:
    global _DEFAULT_REGISTRY
    if _DEFAULT_REGISTRY is None:
        _DEFAULT_REGISTRY = ProviderRegistry.build_default(settings)
    return _DEFAULT_REGISTRY

