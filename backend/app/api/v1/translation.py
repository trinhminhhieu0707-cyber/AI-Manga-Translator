from typing import Optional, Union
from fastapi import APIRouter, Depends, Response, status
from sqlalchemy.orm import Session

from app.config import get_settings
from app.core.database import get_db
from app.providers.registry import get_provider_registry
from app.schemas.job import JobResponse
from app.schemas.translation import (
    ChapterTranslateEstimateResponse,
    GlossaryEntryCreate,
    GlossaryEntryResponse,
    GlossaryEntryUpdate,
    GlossaryImportRequest,
    GlossaryImportResponse,
    GlossaryListResponse,
    PageTranslationsResponse,
    TranslateChapterRequest,
    TranslatePageRequest,
    TranslationBubbleItemResponse,
    TranslationDryRunResponse,
    TranslationProviderKeySaveRequest,
    TranslationProviderKeySaveResponse,
    TranslationProvidersResponse,
    TranslationReviewBatchRequest,
    TranslationReviewBatchResponse,
    TranslationSettingsResponse,
    TranslationSettingsUpdate,
    TranslationUpdateRequest,
)
from app.services import job_service, translation_service

router = APIRouter(tags=["translation"])


# ---------------------------------------------------------------------------
# Provider status & one-way keyring key management
# ---------------------------------------------------------------------------

@router.get("/providers/translation", response_model=TranslationProvidersResponse)
def list_translation_providers(db: Session = Depends(get_db)):
    settings = get_settings()
    registry = get_provider_registry(settings)
    return translation_service.list_translation_provider_statuses(db, settings, registry)


@router.post("/providers/translation/key", response_model=TranslationProviderKeySaveResponse)
def save_translation_provider_key(
    req: TranslationProviderKeySaveRequest,
    db: Session = Depends(get_db),
):
    settings = get_settings()
    registry = get_provider_registry(settings)
    return translation_service.save_translation_provider_key_and_config(db, settings, registry, req)


# ---------------------------------------------------------------------------
# Glossary CRUD & CSV import/export
# ---------------------------------------------------------------------------

@router.get("/projects/{project_id}/glossary", response_model=GlossaryListResponse)
def list_project_glossary(
    project_id: str,
    search: Optional[str] = None,
    db: Session = Depends(get_db),
):
    items = translation_service.list_glossary(db, project_id, search=search)
    return GlossaryListResponse(items=items, total=len(items))


@router.post(
    "/projects/{project_id}/glossary",
    response_model=GlossaryEntryResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_project_glossary_entry(
    project_id: str,
    req: GlossaryEntryCreate,
    db: Session = Depends(get_db),
):
    return translation_service.create_glossary_entry(db, project_id, req)


@router.post("/projects/{project_id}/glossary/import", response_model=GlossaryImportResponse)
def import_project_glossary_csv(
    project_id: str,
    req: GlossaryImportRequest,
    db: Session = Depends(get_db),
):
    return translation_service.import_glossary_csv(db, project_id, req.csv_text)


@router.get("/projects/{project_id}/glossary/export")
def export_project_glossary_csv(
    project_id: str,
    db: Session = Depends(get_db),
):
    csv_body = translation_service.export_glossary_csv(db, project_id)
    return Response(
        content=csv_body,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="glossary_{project_id[:8]}.csv"'},
    )


@router.put("/glossary/{glossary_id}", response_model=GlossaryEntryResponse)
def update_glossary_entry(
    glossary_id: str,
    req: GlossaryEntryUpdate,
    db: Session = Depends(get_db),
):
    return translation_service.update_glossary_entry(db, glossary_id, req)


@router.delete("/glossary/{glossary_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_glossary_entry(
    glossary_id: str,
    db: Session = Depends(get_db),
):
    translation_service.delete_glossary_entry(db, glossary_id)


# ---------------------------------------------------------------------------
# Project translation settings
# ---------------------------------------------------------------------------

@router.get("/projects/{project_id}/translation-settings", response_model=TranslationSettingsResponse)
def get_project_translation_settings(
    project_id: str,
    db: Session = Depends(get_db),
):
    return translation_service.get_translation_settings(db, project_id)


@router.put("/projects/{project_id}/translation-settings", response_model=TranslationSettingsResponse)
def update_project_translation_settings(
    project_id: str,
    req: TranslationSettingsUpdate,
    db: Session = Depends(get_db),
):
    return translation_service.update_translation_settings(db, project_id, req)


# ---------------------------------------------------------------------------
# Translation jobs, dry-run, estimates, and manual review
# ---------------------------------------------------------------------------

@router.post(
    "/pages/{page_id}/translate",
    response_model=Union[TranslationDryRunResponse, JobResponse],
)
def translate_page(
    page_id: str,
    req: Optional[TranslatePageRequest] = None,
    db: Session = Depends(get_db),
):
    req = req or TranslatePageRequest()
    settings = get_settings()
    if req.dry_run:
        registry = get_provider_registry(settings)
        return translation_service.translate_page_sync(db, page_id, settings, registry, req)

    job = job_service.create_page_translate_job(
        db,
        page_id,
        bubble_ids=req.bubble_ids,
        force=req.force,
        overwrite_manual=req.overwrite_manual,
        provider=req.provider,
        model_name=req.model_name,
        chapter_notes=req.chapter_notes,
    )
    return job_service._to_job_response(job, db)


@router.get("/chapters/{chapter_id}/translate/estimate", response_model=ChapterTranslateEstimateResponse)
def estimate_chapter_translation(
    chapter_id: str,
    provider: Optional[str] = None,
    model_name: Optional[str] = None,
    db: Session = Depends(get_db),
):
    settings = get_settings()
    return translation_service.estimate_chapter_translation(
        db, chapter_id, settings, provider_name=provider, model_name=model_name
    )


@router.post("/chapters/{chapter_id}/translate", response_model=JobResponse)
def translate_chapter(
    chapter_id: str,
    req: Optional[TranslateChapterRequest] = None,
    db: Session = Depends(get_db),
):
    req = req or TranslateChapterRequest()
    job = job_service.create_chapter_translate_job(
        db,
        chapter_id,
        force=req.force,
        overwrite_manual=req.overwrite_manual,
        provider=req.provider,
        model_name=req.model_name,
        chapter_notes=req.chapter_notes,
    )
    return job_service._to_job_response(job, db)


@router.get("/pages/{page_id}/translations", response_model=PageTranslationsResponse)
def get_page_translations(
    page_id: str,
    db: Session = Depends(get_db),
):
    settings = get_settings()
    return translation_service.get_page_translations(db, page_id, settings)


@router.put("/translations/{translation_id}", response_model=TranslationBubbleItemResponse)
def update_translation(
    translation_id: str,
    req: TranslationUpdateRequest,
    db: Session = Depends(get_db),
):
    settings = get_settings()
    return translation_service.update_translation_manual(db, translation_id, req, settings)


@router.patch("/pages/{page_id}/translations/review", response_model=TranslationReviewBatchResponse)
def review_page_translations(
    page_id: str,
    req: TranslationReviewBatchRequest,
    db: Session = Depends(get_db),
):
    return translation_service.review_page_translations_batch(db, page_id, req)

