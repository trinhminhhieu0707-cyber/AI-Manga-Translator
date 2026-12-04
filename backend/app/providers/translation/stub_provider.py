"""Placeholder NOT_IMPLEMENTED translation providers (e.g., DeepSeek)."""

from __future__ import annotations

from typing import List, Optional, Tuple

from app.providers.base import (
    ProviderHealth,
    ProviderNotImplementedError,
    TranslationProvider,
    TranslationRequest,
    TranslationResponse,
)


class TranslationStubProvider(TranslationProvider):
    provider_type = "translation"
    version = "0.0.0"
    capabilities = []
    supported_languages = ["ja", "en", "vi", "zh", "ko"]
    requires_gpu = False
    license = "N/A (NOT_IMPLEMENTED)"
    status = "NOT_IMPLEMENTED"

    def __init__(self, name: str, display_name: str) -> None:
        self.name = name
        self.display_name = display_name
        self.secret_reference = f"{name}_api_key"

    def is_loaded(self) -> bool:
        return False

    def unload(self) -> None:
        return None

    def healthcheck(self) -> ProviderHealth:
        return ProviderHealth(
            healthy=False,
            model_downloaded=False,
            loaded=False,
            message=f"{self.display_name} chưa được tích hợp (sắp có ở giai đoạn sau).",
        )

    def list_models(self) -> List[str]:
        return []

    def test_connection(self, model_name: Optional[str] = None) -> Tuple[bool, str]:
        return False, f"{self.display_name} chưa được hỗ trợ."

    def translate(self, request: TranslationRequest) -> TranslationResponse:
        raise ProviderNotImplementedError(
            f"Translation provider '{self.name}' ({self.display_name}) is NOT_IMPLEMENTED."
        )

