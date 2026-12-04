from typing import Dict, List, Optional
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.config import get_settings
from app.core.exceptions import NotFoundError, ConflictError, FileValidationError
from app.models.base import utc_now
from app.models.bubble import Bubble
from app.models.chapter import Chapter
from app.models.job import ProcessingJob
from app.models.page import Page
from app.providers.base import ProviderError
from app.providers.registry import get_provider_registry
from app.schemas.inpaint import InpaintJobRequest
from app.schemas.job import DetectJobRequest, JobResponse, RetryPageRequest


def _compute_sub_jobs_summary(db: Session, parent_job_id: str) -> Dict[str, int]:
    stmt = select(ProcessingJob.status).where(ProcessingJob.parent_job_id == parent_job_id)
    statuses = list(db.scalars(stmt).all())
    summary = {"total": len(statuses), "pending": 0, "running": 0, "completed": 0, "failed": 0, "cancelled": 0}
    for st in statuses:
        summary[st] = summary.get(st, 0) + 1
    return summary


def _to_job_response(job: ProcessingJob, db: Optional[Session] = None) -> JobResponse:
    is_sim = job.job_type == "demo"
    sub_summary = None
    if db is not None and job.job_type in ("detect_chapter", "inpaint_chapter", "translate_chapter"):
        sub_summary = _compute_sub_jobs_summary(db, job.id)

    return JobResponse(
        id=job.id,
        chapter_id=job.chapter_id,
        page_id=job.page_id,
        parent_job_id=job.parent_job_id,
        job_type=job.job_type,
        status=job.status,
        current_stage=job.current_stage,
        progress=job.progress,
        error_message=job.error_message,
        retry_count=job.retry_count,
        params=job.params,
        created_at=job.created_at,
        updated_at=job.updated_at,
        is_simulation=is_sim,
        sub_jobs_summary=sub_summary,
    )


def _validate_providers_ready(
    source_language: str,
    detection_provider_name: Optional[str],
    ocr_provider_name: Optional[str],
) -> None:
    settings = get_settings()
    registry = get_provider_registry(settings)

    det = registry.get_detection(detection_provider_name)
    det_health = det.healthcheck()
    if det.status != "IMPLEMENTED":
        raise ConflictError(f"Detection provider '{det.name}' is NOT_IMPLEMENTED.")
    if not det_health.model_downloaded:
        raise ConflictError(
            f"Detection model weights not found for '{det.name}'. {det_health.message}"
        )

    lang = settings.DEFAULT_SOURCE_LANGUAGE if source_language == "auto" else source_language
    try:
        ocr = registry.get_ocr(ocr_provider_name) if ocr_provider_name else registry.get_ocr_for_language(lang)
    except ProviderError as exc:
        raise ConflictError(str(exc))

    ocr_health = ocr.healthcheck()
    if ocr.status != "IMPLEMENTED":
        raise ConflictError(f"OCR provider '{ocr.name}' for '{lang}' is NOT_IMPLEMENTED.")
    if not ocr_health.model_downloaded:
        raise ConflictError(
            f"OCR model weights not found for '{ocr.name}'. {ocr_health.message}"
        )


def create_demo_job(db: Session, chapter_id: str) -> ProcessingJob:
    chapter = db.get(Chapter, chapter_id)
    if not chapter:
        raise NotFoundError("Chapter", chapter_id)

    # Job type explicitly marked as simulated demo
    job = ProcessingJob(
        chapter_id=chapter_id,
        job_type="demo",
        status="pending",
        current_stage="DEMO_SIMULATED_QUEUED",
        progress=0,
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    return job


def create_page_detect_job(
    db: Session,
    page_id: str,
    req: Optional[DetectJobRequest] = None,
    retry_count: int = 0,
) -> ProcessingJob:
    req = req or DetectJobRequest()
    page = db.get(Page, page_id)
    if not page:
        raise NotFoundError("Page", page_id)

    settings = get_settings()
    effective_lang = (req.source_language or page.chapter.project.source_language or settings.DEFAULT_SOURCE_LANGUAGE).lower()
    _validate_providers_ready(effective_lang, req.detection_provider, req.ocr_provider)

    effective_mode = getattr(req, "mode", None) or ("keep_manual" if req.preserve_manual else "reset_all")
    effective_preserve_manual = False if effective_mode == "reset_all" else True
    effective_force = True if effective_mode == "reset_all" else req.force

    job = ProcessingJob(
        chapter_id=page.chapter_id,
        page_id=page.id,
        job_type="detect_page",
        status="pending",
        current_stage="QUEUED",
        progress=0,
        retry_count=retry_count,
        params={
            "force": effective_force,
            "source_language": effective_lang,
            "detection_provider": req.detection_provider,
            "ocr_provider": req.ocr_provider,
            "mode": effective_mode,
            "preserve_manual": effective_preserve_manual,
        },
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    return job


def retry_page_detect_job(
    db: Session,
    page_id: str,
    req: Optional[RetryPageRequest] = None,
) -> ProcessingJob:
    req = req or RetryPageRequest()
    page = db.get(Page, page_id)
    if not page:
        raise NotFoundError("Page", page_id)

    prev_stmt = (
        select(ProcessingJob)
        .where(ProcessingJob.page_id == page_id)
        .order_by(ProcessingJob.created_at.desc())
        .limit(1)
    )
    prev_job = db.scalar(prev_stmt)
    next_retry = (prev_job.retry_count + 1) if prev_job else 1

    detect_req = DetectJobRequest(
        force=False,  # Reuse valid cached stages from processing_runs!
        source_language=req.source_language,
        preserve_manual=req.preserve_manual,
    )
    return create_page_detect_job(db, page_id, detect_req, retry_count=next_retry)


def create_chapter_detect_job(
    db: Session,
    chapter_id: str,
    req: Optional[DetectJobRequest] = None,
) -> ProcessingJob:
    req = req or DetectJobRequest()
    chapter = db.get(Chapter, chapter_id)
    if not chapter:
        raise NotFoundError("Chapter", chapter_id)

    pages = list(
        db.scalars(
            select(Page).where(Page.chapter_id == chapter_id).order_by(Page.page_number.asc())
        ).all()
    )
    if not pages:
        raise FileValidationError(f"Chapter '{chapter_id}' has no uploaded pages to detect.")

    settings = get_settings()
    effective_lang = (req.source_language or chapter.project.source_language or settings.DEFAULT_SOURCE_LANGUAGE).lower()
    _validate_providers_ready(effective_lang, req.detection_provider, req.ocr_provider)

    effective_mode = getattr(req, "mode", None) or ("keep_manual" if req.preserve_manual else "reset_all")
    effective_preserve_manual = False if effective_mode == "reset_all" else True
    effective_force = True if effective_mode == "reset_all" else req.force

    params = {
        "force": effective_force,
        "source_language": effective_lang,
        "detection_provider": req.detection_provider,
        "ocr_provider": req.ocr_provider,
        "mode": effective_mode,
        "preserve_manual": effective_preserve_manual,
    }

    parent_job = ProcessingJob(
        chapter_id=chapter_id,
        job_type="detect_chapter",
        status="pending",
        current_stage="QUEUED",
        progress=0,
        params=params,
    )
    db.add(parent_job)
    db.flush()

    for page in pages:
        child = ProcessingJob(
            chapter_id=chapter_id,
            page_id=page.id,
            parent_job_id=parent_job.id,
            job_type="detect_page_child",
            status="pending",
            current_stage="QUEUED",
            progress=0,
            params=params,
        )
        db.add(child)

    db.commit()
    db.refresh(parent_job)
    return parent_job


def get_job(db: Session, job_id: str) -> ProcessingJob:
    job = db.get(ProcessingJob, job_id)
    if not job:
        raise NotFoundError("ProcessingJob", job_id)
    return job


def cancel_job(db: Session, job_id: str) -> ProcessingJob:
    job = get_job(db, job_id)
    if job.status in ("completed", "failed"):
        raise ConflictError(f"Cannot cancel job in '{job.status}' state.")

    job.status = "cancelled"
    job.current_stage = "DEMO_SIMULATED_CANCELLED" if job.job_type == "demo" else "CANCELLED"
    job.updated_at = utc_now()

    if job.job_type in ("detect_chapter", "inpaint_chapter", "translate_chapter"):
        db.execute(
            update(ProcessingJob)
            .where(
                ProcessingJob.parent_job_id == job.id,
                ProcessingJob.status.in_(["pending", "running"]),
            )
            .values(status="cancelled", current_stage="CANCELLED", updated_at=utc_now())
        )

    db.commit()
    db.refresh(job)
    return job


def _validate_inpaint_provider_ready(
    method: str = "auto",
    inpaint_provider_name: Optional[str] = None,
) -> str:
    settings = get_settings()
    registry = get_provider_registry(settings)
    target = inpaint_provider_name or ("lama_onnx" if method == "lama" else settings.INPAINT_PROVIDER)
    try:
        provider = registry.get_inpainting(target)
    except ProviderError as exc:
        raise ConflictError(str(exc)) from exc
    if provider.status != "IMPLEMENTED":
        raise ConflictError(f"Inpainting provider '{provider.name}' is {provider.status}.")
    health = provider.healthcheck()
    if not health.healthy:
        raise ConflictError(health.message)
    return provider.name


def create_page_inpaint_job(
    db: Session,
    page_id: str,
    req: Optional[InpaintJobRequest] = None,
) -> ProcessingJob:
    req = req or InpaintJobRequest()
    page = db.get(Page, page_id)
    if not page:
        raise NotFoundError("Page", page_id)

    if req.bubble_ids:
        target_bubs = list(
            db.scalars(
                select(Bubble).where(Bubble.page_id == page_id, Bubble.id.in_(req.bubble_ids))
            ).all()
        )
        if len(target_bubs) != len(set(req.bubble_ids)) or any(b.is_ignored for b in target_bubs):
            raise FileValidationError(
                f"Page '{page_id}' contains invalid or ignored bubble_ids for inpainting."
            )
    else:
        eligible_stmt = select(Bubble.id).where(
            Bubble.page_id == page_id,
            Bubble.is_ignored == False,  # noqa: E712
        )
        if req.include_types:
            eligible_stmt = eligible_stmt.where(Bubble.bubble_type.in_(list(req.include_types)))
        if db.scalar(eligible_stmt.limit(1)) is None:
            raise FileValidationError(
                f"Page '{page_id}' has no eligible bubbles to inpaint."
            )

    provider_name = _validate_inpaint_provider_ready(req.method, req.provider)
    settings = get_settings()
    eff_dilate = settings.INPAINT_DEFAULT_DILATE_PX if req.dilate_px is None else req.dilate_px

    job = ProcessingJob(
        chapter_id=page.chapter_id,
        page_id=page.id,
        job_type="inpaint_page",
        status="pending",
        current_stage="QUEUED",
        progress=0,
        params={
            "bubble_ids": req.bubble_ids,
            "include_types": list(req.include_types),
            "dilate_px": eff_dilate,
            "method": req.method,
            "inpaint_provider": provider_name,
            "force": req.force,
            "allow_high_risk": req.allow_high_risk,
        },
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    return job


def create_chapter_inpaint_job(
    db: Session,
    chapter_id: str,
    req: Optional[InpaintJobRequest] = None,
) -> ProcessingJob:
    req = req or InpaintJobRequest()
    chapter = db.get(Chapter, chapter_id)
    if not chapter:
        raise NotFoundError("Chapter", chapter_id)

    pages = list(
        db.scalars(
            select(Page).where(Page.chapter_id == chapter_id).order_by(Page.page_number.asc())
        ).all()
    )
    if not pages:
        raise FileValidationError(f"Chapter '{chapter_id}' has no uploaded pages to inpaint.")

    provider_name = _validate_inpaint_provider_ready(req.method, req.provider)
    settings = get_settings()
    eff_dilate = settings.INPAINT_DEFAULT_DILATE_PX if req.dilate_px is None else req.dilate_px

    params = {
        "include_types": list(req.include_types),
        "dilate_px": eff_dilate,
        "method": req.method,
        "inpaint_provider": provider_name,
        "force": req.force,
        "allow_high_risk": req.allow_high_risk,
    }

    parent_job = ProcessingJob(
        chapter_id=chapter_id,
        job_type="inpaint_chapter",
        status="pending",
        current_stage="QUEUED",
        progress=0,
        params=params,
    )
    db.add(parent_job)
    db.flush()

    for page in pages:
        child = ProcessingJob(
            chapter_id=chapter_id,
            page_id=page.id,
            parent_job_id=parent_job.id,
            job_type="inpaint_page_child",
            status="pending",
            current_stage="QUEUED",
            progress=0,
            params=params,
        )
        db.add(child)

    db.commit()
    db.refresh(parent_job)
    return parent_job


def _validate_detection_provider_ready(
    detection_provider_name: Optional[str] = None,
) -> str:
    settings = get_settings()
    registry = get_provider_registry(settings)
    try:
        det = registry.get_detection(detection_provider_name)
    except ProviderError as exc:
        raise ConflictError(str(exc)) from exc
    if det.status != "IMPLEMENTED":
        raise ConflictError(f"Detection provider '{det.name}' is {det.status}.")
    health = det.healthcheck()
    if not health.healthy:
        raise ConflictError(health.message)
    return det.name


def create_attach_bubble_job(db: Session, bubble_id: str) -> ProcessingJob:
    bubble = db.get(Bubble, bubble_id)
    if not bubble:
        raise NotFoundError("Bubble", bubble_id)
    page = db.get(Page, bubble.page_id)
    if not page:
        raise NotFoundError("Page", bubble.page_id)
    det_name = _validate_detection_provider_ready()

    job = ProcessingJob(
        chapter_id=page.chapter_id,
        page_id=page.id,
        job_type="attach_bubbles",
        status="pending",
        current_stage="QUEUED",
        progress=0,
        params={"bubble_id": bubble.id, "detection_provider": det_name},
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    return job


def create_page_attach_bubbles_job(db: Session, page_id: str) -> ProcessingJob:
    page = db.get(Page, page_id)
    if not page:
        raise NotFoundError("Page", page_id)
    det_name = _validate_detection_provider_ready()

    job = ProcessingJob(
        chapter_id=page.chapter_id,
        page_id=page.id,
        job_type="attach_bubbles",
        status="pending",
        current_stage="QUEUED",
        progress=0,
        params={"bubble_ids": None, "detection_provider": det_name},
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    return job


def _validate_translation_provider_ready(
    provider_name: Optional[str] = None,
) -> str:
    settings = get_settings()
    registry = get_provider_registry(settings)
    target = (provider_name or settings.TRANSLATION_PROVIDER).strip().lower()
    prov = registry.get_translation(target)
    if prov.status != "IMPLEMENTED":
        raise ConflictError(f"Nhà cung cấp dịch '{target}' chưa được hỗ trợ.")
    health = prov.healthcheck()
    if not health.healthy:
        raise ConflictError(health.message)
    return target


def create_page_translate_job(
    db: Session,
    page_id: str,
    *,
    bubble_ids: Optional[List[str]] = None,
    force: bool = False,
    overwrite_manual: bool = False,
    provider: Optional[str] = None,
    model_name: Optional[str] = None,
    chapter_notes: Optional[str] = None,
) -> ProcessingJob:
    page = db.get(Page, page_id)
    if not page:
        raise NotFoundError("Page", page_id)

    prov_name = _validate_translation_provider_ready(provider)
    job = ProcessingJob(
        chapter_id=page.chapter_id,
        page_id=page.id,
        job_type="translate_page",
        status="pending",
        current_stage="QUEUED",
        progress=0,
        params={
            "bubble_ids": bubble_ids,
            "force": force,
            "overwrite_manual": overwrite_manual,
            "provider": prov_name,
            "model_name": model_name,
            "chapter_notes": chapter_notes,
        },
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    return job


def create_chapter_translate_job(
    db: Session,
    chapter_id: str,
    *,
    force: bool = False,
    overwrite_manual: bool = False,
    provider: Optional[str] = None,
    model_name: Optional[str] = None,
    chapter_notes: Optional[str] = None,
) -> ProcessingJob:
    chapter = db.get(Chapter, chapter_id)
    if not chapter:
        raise NotFoundError("Chapter", chapter_id)

    pages = list(
        db.scalars(
            select(Page).where(Page.chapter_id == chapter_id).order_by(Page.page_number.asc())
        ).all()
    )
    if not pages:
        raise FileValidationError(f"Chapter '{chapter_id}' has no uploaded pages to translate.")

    prov_name = _validate_translation_provider_ready(provider)
    params = {
        "force": force,
        "overwrite_manual": overwrite_manual,
        "provider": prov_name,
        "model_name": model_name,
        "chapter_notes": chapter_notes,
    }
    parent_job = ProcessingJob(
        chapter_id=chapter_id,
        job_type="translate_chapter",
        status="pending",
        current_stage="QUEUED",
        progress=0,
        params=params,
    )
    db.add(parent_job)
    db.flush()

    for page in pages:
        db.add(
            ProcessingJob(
                chapter_id=chapter_id,
                page_id=page.id,
                parent_job_id=parent_job.id,
                job_type="translate_page_child",
                status="pending",
                current_stage="QUEUED",
                progress=0,
                params=params,
            )
        )
    db.commit()
    db.refresh(parent_job)
    return parent_job

