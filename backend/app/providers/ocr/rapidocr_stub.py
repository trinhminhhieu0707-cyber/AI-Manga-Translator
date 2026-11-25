"""
NOT_IMPLEMENTED placeholder OCR providers for Chinese, Korean, and English.

Spec v3 Section 2 & Task M2a:
- Providers not yet integrated MUST explicitly report status='NOT_IMPLEMENTED'
- Designed around Apache-2.0 RapidOCR / PP-OCRv4 ONNX for post-M2a expansion.
"""

from __future__ import annotations

from typing import List
from PIL import Image

from app.providers.base import (
    OCRProvider,
    OCRResultData,
    ProviderHealth,
    ProviderNotImplementedError,
    ProviderStatus,
)


class RapidOCRStubProvider(OCRProvider):
    """Explicit NOT_IMPLEMENTED OCR provider slot for zh / ko / en."""

    version = "0.0.0-stub"
    capabilities = ["ocr_horizontal", "ocr_multilingual"]
    requires_gpu = False
    license = "Apache-2.0 (planned: RapidOCR / PaddleOCR PP-OCRv4)"
    status: ProviderStatus = "NOT_IMPLEMENTED"

    def __init__(self, lang_code: str, display_lang: str) -> None:
        self.name = f"rapidocr_{lang_code}"
        self.supported_languages = [lang_code]
        self._lang_code = lang_code
        self._display_lang = display_lang

    def is_loaded(self) -> bool:
        return False

    def unload(self) -> None:
        return None

    def healthcheck(self) -> ProviderHealth:
        return ProviderHealth(
            healthy=False,
            model_downloaded=False,
            loaded=False,
            message=(
                f"NOT_IMPLEMENTED: OCR for {self._display_lang} ({self._lang_code}) "
                "is deferred beyond M2a (Japanese priority). Planned backend: RapidOCR (Apache-2.0)."
            ),
            details={"planned_engine": "rapidocr-onnxruntime", "language": self._lang_code},
        )

    def recognize(self, crop: Image.Image, lang_hint: str = "ja") -> OCRResultData:
        raise ProviderNotImplementedError(
            f"OCR provider '{self.name}' for '{self._display_lang}' is NOT_IMPLEMENTED in M2a."
        )

