from fastapi import APIRouter

from app.config import get_settings
from app.providers.registry import get_provider_registry
from app.schemas.provider import ProviderInfoResponse, ProvidersListResponse

router = APIRouter(prefix="/providers", tags=["providers"])


@router.get("", response_model=ProvidersListResponse)
def list_providers():
    settings = get_settings()
    registry = get_provider_registry(settings)
    items = [ProviderInfoResponse(**info) for info in registry.list_all()]
    return ProvidersListResponse(
        providers=items,
        default_detection_provider=settings.DETECTION_PROVIDER,
        default_ocr_provider_ja=settings.OCR_PROVIDER_JA,
        models_root=str(settings.MODELS_ROOT),
    )

