from pathlib import Path
from typing import List, Tuple
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.config import get_settings
from app.core.exceptions import NotFoundError, FileValidationError
from app.engines.review_flags import check_low_resolution_warning, resolve_bubble_review_state
from app.models.bubble import Bubble
from app.models.chapter import Chapter
from app.models.page import Page
from app.models.asset import Asset
from app.schemas.page import (
    PageResponse,
    PageDetailResponse,
    AssetResponse,
    ReorderPagesRequest,
)
from app.storage.file_store import FileStore


def _to_page_response(page: Page) -> PageResponse:
    settings = get_settings()
    low_res_warn = check_low_resolution_warning(
        page.width, page.height, settings.LOW_RESOLUTION_LONG_EDGE_THRESHOLD
    )
    bubbles = page.bubbles if "bubbles" in page.__dict__ else []
    bubble_count = len(bubbles)
    needs_review_count = 0
    for b in bubbles:
        ocr_list = list(b.ocr_results or []) if "ocr_results" in b.__dict__ else []
        current_ocr = next((o for o in reversed(ocr_list) if o.is_current), None)
        if current_ocr is None and ocr_list:
            current_ocr = ocr_list[-1]
        ocr_invalidated = current_ocr is not None and current_ocr.status == "invalidated"
        geom = b.geometry or {}
        crop_boxes = geom.get("text_regions") or ([geom["bbox"]] if "bbox" in geom else None)
        b_needs_review, _reasons, _is_punct = resolve_bubble_review_state(
            bubble_type=b.bubble_type,
            bubble_status=b.status,
            source_class=geom.get("source_class"),
            det_confidence=b.confidence,
            is_manual_bubble=b.is_manual,
            ocr_text=current_ocr.source_text if current_ocr else None,
            ocr_confidence=current_ocr.confidence if current_ocr else None,
            ocr_is_manual_edit=current_ocr.is_manual_edit if current_ocr else False,
            ocr_status=current_ocr.status if current_ocr else None,
            low_det_threshold=settings.LOW_DETECTION_SCORE_THRESHOLD,
            low_ocr_threshold=settings.resolve_low_ocr_threshold(
                current_ocr.provider if current_ocr else None
            ),
            crop_boxes=crop_boxes,
            punctuation_chars=settings.OCR_PUNCTUATION_ONLY_CHARS,
            ocr_provider=current_ocr.provider if current_ocr else None,
        )
        if not getattr(b, "is_ignored", False) and (b_needs_review or ocr_invalidated):
            needs_review_count += 1
    ignored_count = sum(1 for b in bubbles if getattr(b, "is_ignored", False))

    active_job = None
    last_error = None
    if "jobs" in page.__dict__ and page.jobs:
        for j in sorted(page.jobs, key=lambda job: job.created_at, reverse=True):
            if j.status in ("pending", "running"):
                active_job = j
                break
            if j.status == "failed" and last_error is None:
                last_error = j.error_message

    return PageResponse(
        id=page.id,
        chapter_id=page.chapter_id,
        page_number=page.page_number,
        original_filename=page.original_filename,
        width=page.width,
        height=page.height,
        file_size=page.file_size,
        checksum=page.checksum,
        detected_source_language=page.detected_source_language,
        status=page.status,
        low_resolution=low_res_warn is not None,
        low_resolution_warning=low_res_warn,
        bubble_count=bubble_count,
        needs_review_count=needs_review_count,
        ignored_count=ignored_count,
        active_job_id=active_job.id if active_job else None,
        active_job_status=active_job.status if active_job else None,
        active_job_stage=active_job.current_stage if active_job else None,
        active_job_progress=active_job.progress if active_job else None,
        last_error=last_error,
        created_at=page.created_at,
        thumbnail_url=f"/api/v1/pages/{page.id}/thumbnail",
        image_url=f"/api/v1/pages/{page.id}/image",
    )


def get_pages_by_chapter(db: Session, chapter_id: str) -> List[PageResponse]:
    # Ensure chapter exists
    chapter = db.get(Chapter, chapter_id)
    if not chapter:
        raise NotFoundError("Chapter", chapter_id)

    stmt = (
        select(Page)
        .options(selectinload(Page.bubbles).selectinload(Bubble.ocr_results), selectinload(Page.jobs))
        .where(Page.chapter_id == chapter_id)
        .order_by(Page.page_number.asc())
    )
    pages = db.scalars(stmt).all()
    return [_to_page_response(p) for p in pages]


def get_page(db: Session, page_id: str) -> Page:
    page = db.get(Page, page_id)
    if not page:
        raise NotFoundError("Page", page_id)
    return page


def get_page_detail(db: Session, page_id: str) -> PageDetailResponse:
    stmt_page = (
        select(Page)
        .options(selectinload(Page.bubbles).selectinload(Bubble.ocr_results), selectinload(Page.jobs))
        .where(Page.id == page_id)
    )
    page = db.scalar(stmt_page)
    if not page:
        raise NotFoundError("Page", page_id)
    stmt = select(Asset).where(Asset.page_id == page_id).order_by(Asset.created_at.asc())
    assets = db.scalars(stmt).all()
    asset_responses = [
        AssetResponse(
            id=a.id,
            page_id=a.page_id,
            asset_type=a.asset_type,
            file_path=a.file_path,
            mime_type=a.mime_type,
            checksum=a.checksum,
            version=a.version,
            status=getattr(a, "status", "active"),
            metadata_json=getattr(a, "metadata_json", None),
            created_at=a.created_at,
        )
        for a in assets
    ]

    base_resp = _to_page_response(page)
    return PageDetailResponse(
        **base_resp.model_dump(),
        assets=asset_responses,
    )


def delete_page(db: Session, page_id: str, file_store: FileStore) -> None:
    page = get_page(db, page_id)

    # 1. Explicitly unlink all stored asset files + delete page directory
    for asset in list(db.scalars(select(Asset).where(Asset.page_id == page_id)).all()):
        try:
            file_store.delete_file(file_store.from_relative_path(asset.file_path))
        except Exception:
            pass
    try:
        orig_file = file_store.from_relative_path(page.original_path)
        page_dir = orig_file.parent
        file_store.delete_directory(page_dir)
    except Exception:
        pass

    # 2. Delete database record (cascades to assets, jobs)
    db.delete(page)
    db.commit()


def reorder_pages(
    db: Session, chapter_id: str, request: ReorderPagesRequest
) -> List[PageResponse]:
    chapter = db.get(Chapter, chapter_id)
    if not chapter:
        raise NotFoundError("Chapter", chapter_id)

    stmt = select(Page).where(Page.chapter_id == chapter_id)
    existing_pages = {p.id: p for p in db.scalars(stmt).all()}

    if len(request.orders) != len(existing_pages):
        raise FileValidationError(
            f"Reorder count mismatch. Chapter has {len(existing_pages)} pages, received {len(request.orders)}."
        )

    requested_ids = {item.page_id for item in request.orders}
    if requested_ids != set(existing_pages.keys()):
        raise FileValidationError("Invalid page IDs provided in reorder request.")

    new_numbers = [item.page_number for item in request.orders]
    expected_numbers = set(range(1, len(existing_pages) + 1))
    if set(new_numbers) != expected_numbers:
        raise FileValidationError(
            f"Page numbers must form a contiguous sequence from 1 to {len(existing_pages)}."
        )

    # Step 1: Assign temporary negative numbers to avoid unique constraint collisions
    for idx, item in enumerate(request.orders, start=1):
        page = existing_pages[item.page_id]
        page.page_number = -idx
    db.flush()

    # Step 2: Assign target numbers
    for item in request.orders:
        page = existing_pages[item.page_id]
        page.page_number = item.page_number

    db.commit()

    # Return updated list in order
    stmt_sorted = select(Page).where(Page.chapter_id == chapter_id).order_by(Page.page_number.asc())
    sorted_pages = db.scalars(stmt_sorted).all()
    return [_to_page_response(p) for p in sorted_pages]


def get_page_image_path(page: Page, file_store: FileStore) -> Tuple[Path, str]:
    abs_path = file_store.from_relative_path(page.original_path)
    if not abs_path.exists():
        raise NotFoundError("Image file on disk", page.original_path)

    ext = abs_path.suffix.lower()
    mime_type = "image/png"
    if ext in (".jpg", ".jpeg"):
        mime_type = "image/jpeg"
    elif ext == ".webp":
        mime_type = "image/webp"

    return abs_path, mime_type


def get_page_thumbnail_path(db: Session, page_id: str, file_store: FileStore) -> Tuple[Path, str]:
    page = get_page(db, page_id)
    stmt = select(Asset).where(Asset.page_id == page_id, Asset.asset_type == "thumbnail")
    thumb_asset = db.scalar(stmt)
    if not thumb_asset:
        raise NotFoundError("Thumbnail asset", page_id)

    abs_path = file_store.from_relative_path(thumb_asset.file_path)
    if not abs_path.exists():
        raise NotFoundError("Thumbnail file on disk", thumb_asset.file_path)

    return abs_path, thumb_asset.mime_type

