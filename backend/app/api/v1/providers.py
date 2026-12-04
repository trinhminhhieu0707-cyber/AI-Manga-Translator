from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.config import get_settings
from app.core.database import get_db
from app.providers.registry import get_provider_registry
from app.schemas.provider import ProviderInfoResponse, ProvidersListResponse
from app.services.reaper_service import check_worker_status

router = APIRouter(prefix="/providers", tags=["providers"])


@router.get("", response_model=ProvidersListResponse)
def list_providers(db: Session = Depends(get_db)):
    settings = get_settings()
    registry = get_provider_registry(settings)
    items = [ProviderInfoResponse(**info) for info in registry.list_all()]
    implemented_ocr_languages = sorted(
        {
            str(lang).lower()
            for info in items
            if info.provider_type == "ocr" and info.status == "IMPLEMENTED"
            for lang in (info.supported_languages or [])
        }
    )
    worker_online, active_workers = check_worker_status(db, threshold_seconds=15)
    return ProvidersListResponse(
        providers=items,
        default_detection_provider=settings.DETECTION_PROVIDER,
        default_ocr_provider_ja=settings.OCR_PROVIDER_JA,
        default_inpainting_provider=settings.INPAINT_PROVIDER,
        default_source_language=settings.DEFAULT_SOURCE_LANGUAGE,
        implemented_ocr_languages=implemented_ocr_languages,
        models_root=str(settings.MODELS_ROOT),
        worker_online=worker_online,
        active_workers=active_workers,
    )

