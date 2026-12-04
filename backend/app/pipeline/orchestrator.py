"""
Pipeline orchestrator for M2a (preprocessing -> detection -> ocr -> reading_order).

Connects DB state, FileStore, ProviderRegistry, stages, cache/invalidation,
and cancellation/progress callbacks cleanly without hardcoding specific AI libraries.
"""

from __future__ import annotations

import gc
from typing import Callable, Optional
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.core.exceptions import NotFoundError
from app.core.logging import get_logger
from app.models.base import utc_now
from app.models.page import Page
from app.pipeline.pipeline_context import PipelineContext
from app.pipeline.stages.base import record_stage_run
from app.pipeline.stages.detection import run_detection_stage
from app.pipeline.stages.inpainting import run_inpainting_stage
from app.pipeline.stages.ocr import run_ocr_stage
from app.pipeline.stages.preprocessing import run_preprocessing_stage
from app.pipeline.stages.reading_order import run_reading_order_stage
from app.providers.registry import ProviderRegistry, get_provider_registry
from app.storage.file_store import FileStore

logger = get_logger("pipeline.orchestrator")


class JobCancelledException(RuntimeError):
    """Raised cleanly when a job is cancelled mid-pipeline."""


def run_page_detect_pipeline(
    db: Session,
    page_id: str,
    job_id: Optional[str] = None,
    force: bool = False,
    source_language: Optional[str] = None,
    detection_provider_name: Optional[str] = None,
    ocr_provider_name: Optional[str] = None,
    preserve_manual: bool = True,
    settings: Optional[Settings] = None,
    registry: Optional[ProviderRegistry] = None,
    file_store: Optional[FileStore] = None,
    check_cancelled: Optional[Callable[[], bool]] = None,
    progress_callback: Optional[Callable[[str, int], None]] = None,
) -> PipelineContext:
    settings = settings or get_settings()
    registry = registry or get_provider_registry(settings)
    file_store = file_store or FileStore(settings.STORAGE_ROOT)

    page = db.get(Page, page_id)
    if not page:
        raise NotFoundError("Page", page_id)

    chapter = page.chapter
    project = chapter.project

    effective_lang = (source_language or project.source_language or settings.DEFAULT_SOURCE_LANGUAGE).lower()
    det_provider = registry.get_detection(detection_provider_name)
    ocr_lang_target = settings.DEFAULT_SOURCE_LANGUAGE if effective_lang == "auto" else effective_lang
    ocr_provider = (
        registry.get_ocr(ocr_provider_name)
        if ocr_provider_name
        else registry.get_ocr_for_language(ocr_lang_target)
    )

    img_path = file_store.from_relative_path(page.original_path)

    ctx = PipelineContext(
        page_id=page.id,
        chapter_id=chapter.id,
        project_id=project.id,
        job_id=job_id,
        image_path=img_path,
        page_checksum=page.checksum,
        width=page.width,
        height=page.height,
        source_language=effective_lang,
        reading_direction=project.reading_direction,
        force=force,
        preserve_manual=preserve_manual,
        detection_provider_name=det_provider.name,
        ocr_provider_name=ocr_provider.name,
    )

    def _guard_cancel(stage: str, pct: int) -> None:
        if check_cancelled and check_cancelled():
            raise JobCancelledException(f"Job cancelled before stage {stage}")
        if progress_callback:
            progress_callback(stage, pct)

    current_stage = "PREPROCESSING"
    try:
        # 1. Preprocessing
        current_stage = "PREPROCESSING"
        _guard_cancel("PREPROCESSING", 5)
        run_preprocessing_stage(db, ctx, settings)
        db.commit()
        _guard_cancel("PREPROCESSING_DONE", 15)

        # 2. Detection
        current_stage = "DETECTION"
        run_detection_stage(db, ctx, settings, det_provider)
        db.commit()
        _guard_cancel("DETECTION_DONE", 50)

        # Optional memory release on tight RAM machines
        if settings.UNLOAD_DETECTOR_BEFORE_OCR and det_provider.is_loaded():
            det_provider.unload()
            gc.collect()

        # 3. OCR
        current_stage = "OCR"
        run_ocr_stage(db, ctx, settings, ocr_provider)
        db.commit()
        _guard_cancel("OCR_DONE", 85)

        # 4. Reading Order
        current_stage = "READING_ORDER"
        run_reading_order_stage(db, ctx, settings)
        page.status = "detected"
        db.commit()
        if progress_callback:
            progress_callback("READING_ORDER_DONE", 100)

        return ctx

    except JobCancelledException:
        db.rollback()
        raise
    except Exception as exc:
        db.rollback()
        stage_key = current_stage.lower()
        try:
            record_stage_run(
                db=db,
                job_id=job_id,
                page_id=page_id,
                stage_name=stage_key,
                status="failed",
                input_hash=ctx.stage_hashes.get(stage_key, page.checksum),
                provider=det_provider.name if stage_key == "detection" else (
                    ocr_provider.name if stage_key == "ocr" else stage_key
                ),
                provider_version=det_provider.version if stage_key == "detection" else (
                    ocr_provider.version if stage_key == "ocr" else "1.0"
                ),
                error_message=str(exc),
                completed_at=utc_now(),
            )
            page_ref = db.get(Page, page_id)
            if page_ref:
                page_ref.status = "failed"
            db.commit()
        except Exception:
            db.rollback()
        raise
    finally:
        was_tiled = len(ctx.tiles) > 1
        ctx.close()
        if was_tiled:
            gc.collect()


def run_page_inpaint_pipeline(
    db: Session,
    page_id: str,
    job_id: Optional[str] = None,
    bubble_ids: Optional[list[str]] = None,
    include_types: tuple[str, ...] = ("speech", "narration"),
    dilate_px: Optional[int] = None,
    method: str = "auto",
    inpaint_provider_name: Optional[str] = None,
    force: bool = False,
    allow_high_risk: bool = False,
    settings: Optional[Settings] = None,
    registry: Optional[ProviderRegistry] = None,
    file_store: Optional[FileStore] = None,
    check_cancelled: Optional[Callable[[], bool]] = None,
    progress_callback: Optional[Callable[[str, int], None]] = None,
) -> dict:
    settings = settings or get_settings()
    registry = registry or get_provider_registry(settings)
    file_store = file_store or FileStore(settings.STORAGE_ROOT)

    page = db.get(Page, page_id)
    if not page:
        raise NotFoundError("Page", page_id)

    target_prov_name = (
        "lama_onnx" if (method or "").lower() == "lama" else (inpaint_provider_name or settings.INPAINT_PROVIDER)
    )
    provider = registry.get_inpainting(target_prov_name)

    try:
        return run_inpainting_stage(
            db,
            page=page,
            job_id=job_id,
            settings=settings,
            provider=provider,
            file_store=file_store,
            bubble_ids=bubble_ids,
            include_types=include_types,
            dilate_px=dilate_px,
            method=method,
            force=force,
            allow_high_risk=allow_high_risk,
            check_cancelled=check_cancelled,
            progress_callback=progress_callback,
        )
    except JobCancelledException:
        db.rollback()
        raise
    except Exception as exc:
        db.rollback()
        try:
            record_stage_run(
                db=db,
                job_id=job_id,
                page_id=page_id,
                stage_name="inpainting",
                status="failed",
                input_hash=page.checksum,
                provider=provider.name,
                provider_version=provider.version,
                error_message=str(exc),
                completed_at=utc_now(),
            )
            db.commit()
        except Exception:
            db.rollback()
        raise

