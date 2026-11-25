"""
Business logic for Bubbles, OCR history, invalidation, and manual edits (M2a).
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional
from PIL import Image
from sqlalchemy import select, update
from sqlalchemy.orm import Session, selectinload

from app.config import get_settings
from app.core.exceptions import NotFoundError, FileValidationError, ConflictError
from app.models.base import utc_now
from app.models.bubble import Bubble
from app.models.ocr_result import OCRResult
from app.models.page import Page
from app.models.processing_run import ProcessingRun
from app.providers.registry import get_provider_registry
from app.schemas.bubble import (
    BubbleCreateRequest,
    BubbleOCRUpdateRequest,
    BubbleReorderRequest,
    BubbleResponse,
    BubbleUpdateRequest,
    OCRResultResponse,
    PageBubblesResponse,
)
from app.storage.file_store import FileStore


def _to_ocr_response(ocr: OCRResult) -> OCRResultResponse:
    return OCRResultResponse(
        id=ocr.id,
        bubble_id=ocr.bubble_id,
        provider=ocr.provider,
        provider_version=ocr.provider_version,
        source_text=ocr.source_text,
        detected_language=ocr.detected_language,
        confidence=ocr.confidence,
        orientation=ocr.orientation,
        is_manual_edit=ocr.is_manual_edit,
        is_current=ocr.is_current,
        status=ocr.status,
        created_at=ocr.created_at,
    )


def _to_bubble_response(bubble: Bubble, low_conf_threshold: float) -> BubbleResponse:
    ocr_list = list(bubble.ocr_results or [])
    current_ocr = next((o for o in reversed(ocr_list) if o.is_current), None)
    if current_ocr is None and ocr_list:
        current_ocr = ocr_list[-1]

    ocr_invalidated = current_ocr is not None and current_ocr.status == "invalidated"
    low_conf = (
        bubble.confidence < low_conf_threshold
        or bubble.status == "needs_review"
        or (current_ocr is not None and current_ocr.confidence < low_conf_threshold and not current_ocr.is_manual_edit)
    )

    return BubbleResponse(
        id=bubble.id,
        page_id=bubble.page_id,
        panel_id=bubble.panel_id,
        bubble_type=bubble.bubble_type,
        geometry=bubble.geometry,
        mask_path=bubble.mask_path,
        reading_order=bubble.reading_order,
        speaker_id=bubble.speaker_id,
        confidence=bubble.confidence,
        status=bubble.status,
        is_manual=bubble.is_manual,
        order_locked=bubble.order_locked,
        low_confidence=low_conf,
        ocr_invalidated=ocr_invalidated,
        current_ocr=_to_ocr_response(current_ocr) if current_ocr else None,
        ocr_history_count=len(ocr_list),
        created_at=bubble.created_at,
        updated_at=bubble.updated_at,
    )


def invalidate_downstream_runs(
    db: Session,
    page_id: str,
    stage_names: List[str],
) -> None:
    """Mark specified processing_runs on a page as invalidated (Spec v3 Section 5.1)."""
    stmt = (
        update(ProcessingRun)
        .where(
            ProcessingRun.page_id == page_id,
            ProcessingRun.stage_name.in_(stage_names),
            ProcessingRun.status.in_(["completed", "cached"]),
        )
        .values(status="invalidated")
    )
    db.execute(stmt)


def invalidate_bubble_ocr(db: Session, bubble_id: str) -> None:
    """Invalidate existing OCR results for a bubble and downstream OCR/translation runs."""
    stmt = (
        update(OCRResult)
        .where(OCRResult.bubble_id == bubble_id, OCRResult.status == "valid")
        .values(status="invalidated")
    )
    db.execute(stmt)


def get_page_bubbles(db: Session, page_id: str) -> PageBubblesResponse:
    page = db.get(Page, page_id)
    if not page:
        raise NotFoundError("Page", page_id)

    settings = get_settings()
    stmt = (
        select(Bubble)
        .options(selectinload(Bubble.ocr_results))
        .where(Bubble.page_id == page_id)
        .order_by(Bubble.reading_order.asc(), Bubble.created_at.asc())
    )
    bubbles = list(db.scalars(stmt).all())
    responses = [_to_bubble_response(b, settings.LOW_CONFIDENCE_THRESHOLD) for b in bubbles]
    needs_review_count = sum(1 for r in responses if r.low_confidence or r.ocr_invalidated)

    return PageBubblesResponse(
        page_id=page.id,
        detected_source_language=page.detected_source_language,
        low_confidence_threshold=settings.LOW_CONFIDENCE_THRESHOLD,
        total_count=len(responses),
        needs_review_count=needs_review_count,
        bubbles=responses,
    )


def get_bubble(db: Session, bubble_id: str) -> Bubble:
    stmt = select(Bubble).options(selectinload(Bubble.ocr_results)).where(Bubble.id == bubble_id)
    bubble = db.scalar(stmt)
    if not bubble:
        raise NotFoundError("Bubble", bubble_id)
    return bubble


def _crop_bubble_image(page_image: Image.Image, geometry: Dict[str, Any]) -> Image.Image:
    bbox = geometry["bbox"]
    x1 = max(0, int(round(bbox[0])))
    y1 = max(0, int(round(bbox[1])))
    x2 = min(page_image.width, int(round(bbox[2])))
    y2 = min(page_image.height, int(round(bbox[3])))
    if x2 <= x1 or y2 <= y1:
        raise FileValidationError("Bubble bounding box is outside page dimensions.")
    return page_image.crop((x1, y1, x2, y2)).convert("RGB")


def create_manual_bubble(
    db: Session,
    page_id: str,
    req: BubbleCreateRequest,
    file_store: Optional[FileStore] = None,
) -> BubbleResponse:
    page = db.get(Page, page_id)
    if not page:
        raise NotFoundError("Page", page_id)

    settings = get_settings()
    if req.reading_order is None:
        existing_orders = list(
            db.scalars(select(Bubble.reading_order).where(Bubble.page_id == page_id)).all()
        )
        next_order = (max(existing_orders) + 1) if existing_orders else 1
    else:
        next_order = req.reading_order

    geom = dict(req.geometry)
    geom.setdefault("source_class", "manual")
    geom.setdefault("text_regions", [geom["bbox"]])

    bubble = Bubble(
        page_id=page_id,
        bubble_type=req.bubble_type,
        geometry=geom,
        reading_order=next_order,
        confidence=1.0,
        status="manual",
        is_manual=True,
        order_locked=req.reading_order is not None,
    )
    db.add(bubble)
    db.flush()

    if req.source_text is not None:
        ocr = OCRResult(
            bubble_id=bubble.id,
            provider="manual",
            provider_version="1.0",
            source_text=req.source_text,
            detected_language=page.detected_source_language or settings.DEFAULT_SOURCE_LANGUAGE,
            confidence=1.0,
            orientation="unknown",
            is_manual_edit=True,
            is_current=True,
            status="valid",
        )
        db.add(ocr)
    elif req.run_ocr and file_store is not None:
        _execute_single_bubble_ocr(db, page, bubble, file_store)

    # Adding a bubble invalidates downstream reading_order/translation/typeset caches
    invalidate_downstream_runs(db, page_id, ["reading_order", "translation", "typesetting"])

    db.commit()
    bubble = get_bubble(db, bubble.id)
    return _to_bubble_response(bubble, settings.LOW_CONFIDENCE_THRESHOLD)


def update_bubble(
    db: Session,
    bubble_id: str,
    req: BubbleUpdateRequest,
) -> BubbleResponse:
    bubble = get_bubble(db, bubble_id)
    settings = get_settings()

    geometry_changed = False
    if req.geometry is not None and req.geometry != bubble.geometry:
        geom = dict(req.geometry)
        # Ensure text_regions resets to new bbox if user resized frame without explicit text_regions
        if "text_regions" not in req.geometry:
            geom["text_regions"] = [geom["bbox"]]
        bubble.geometry = geom
        bubble.is_manual = True
        geometry_changed = True

    if req.bubble_type is not None:
        bubble.bubble_type = req.bubble_type
    if req.reading_order is not None:
        bubble.reading_order = req.reading_order
        bubble.order_locked = True
    if req.order_locked is not None:
        bubble.order_locked = req.order_locked
    if req.status is not None:
        bubble.status = req.status
    elif geometry_changed:
        bubble.status = "needs_review"

    bubble.updated_at = utc_now()

    if geometry_changed:
        # Spec v3 Section 5.1: editing geometry invalidates OCR + downstream stages for this bubble
        invalidate_bubble_ocr(db, bubble.id)
        invalidate_downstream_runs(db, bubble.page_id, ["ocr", "reading_order", "translation", "typesetting"])

    db.commit()
    bubble = get_bubble(db, bubble.id)
    return _to_bubble_response(bubble, settings.LOW_CONFIDENCE_THRESHOLD)


def delete_bubble(db: Session, bubble_id: str) -> None:
    bubble = get_bubble(db, bubble_id)
    page_id = bubble.page_id
    db.delete(bubble)
    invalidate_downstream_runs(db, page_id, ["reading_order", "translation", "typesetting"])
    db.commit()


def update_bubble_ocr(
    db: Session,
    bubble_id: str,
    req: BubbleOCRUpdateRequest,
) -> OCRResultResponse:
    bubble = get_bubble(db, bubble_id)
    page = db.get(Page, bubble.page_id)

    # Mark prior current OCR results as non-current (history preserved!)
    db.execute(
        update(OCRResult)
        .where(OCRResult.bubble_id == bubble.id, OCRResult.is_current == True)  # noqa: E712
        .values(is_current=False)
    )

    current_existing = next((o for o in reversed(bubble.ocr_results) if o.is_current), None)
    new_ocr = OCRResult(
        bubble_id=bubble.id,
        provider="manual_edit",
        provider_version="1.0",
        source_text=req.source_text,
        detected_language=req.detected_language
        or (current_existing.detected_language if current_existing else None)
        or (page.detected_source_language if page else "ja"),
        confidence=1.0,
        orientation=req.orientation or (current_existing.orientation if current_existing else "unknown"),
        is_manual_edit=True,
        is_current=True,
        status="valid",
    )
    db.add(new_ocr)
    bubble.status = "reviewed"
    bubble.updated_at = utc_now()

    # Spec v3 Section 5.1: editing OCR text invalidates downstream translation/typeset
    invalidate_downstream_runs(db, bubble.page_id, ["translation", "typesetting"])

    db.commit()
    db.refresh(new_ocr)
    return _to_ocr_response(new_ocr)


def update_ocr_result_by_id(
    db: Session,
    ocr_id: str,
    req: BubbleOCRUpdateRequest,
) -> OCRResultResponse:
    ocr = db.get(OCRResult, ocr_id)
    if not ocr:
        raise NotFoundError("OCRResult", ocr_id)
    return update_bubble_ocr(db, ocr.bubble_id, req)


def _execute_single_bubble_ocr(
    db: Session,
    page: Page,
    bubble: Bubble,
    file_store: FileStore,
) -> OCRResult:
    settings = get_settings()
    registry = get_provider_registry(settings)
    lang_hint = (page.detected_source_language or page.chapter.project.source_language or settings.DEFAULT_SOURCE_LANGUAGE)
    if lang_hint in ("auto", "unknown"):
        lang_hint = settings.DEFAULT_SOURCE_LANGUAGE

    ocr_provider = registry.get_ocr_for_language(lang_hint)
    img_path = file_store.from_relative_path(page.original_path)
    if not img_path.exists():
        raise NotFoundError("Image file on disk", page.original_path)

    text_regions = bubble.geometry.get("text_regions") or [bubble.geometry["bbox"]]
    texts: List[str] = []
    confs: List[float] = []
    orientations: List[str] = []
    detected_lang = lang_hint

    with Image.open(img_path) as full_img:
        rgb_img = full_img.convert("RGB")
        for region_box in text_regions:
            crop = _crop_bubble_image(rgb_img, {"bbox": region_box})
            res = ocr_provider.recognize(crop, lang_hint=lang_hint)
            if res.text:
                texts.append(res.text)
            confs.append(res.confidence)
            orientations.append(res.orientation)
            if res.lang:
                detected_lang = res.lang

    joined_text = "\n".join(texts).strip()
    avg_conf = sum(confs) / len(confs) if confs else 0.0
    dom_orientation = orientations[0] if orientations else "unknown"

    db.execute(
        update(OCRResult)
        .where(OCRResult.bubble_id == bubble.id, OCRResult.is_current == True)  # noqa: E712
        .values(is_current=False)
    )

    new_ocr = OCRResult(
        bubble_id=bubble.id,
        provider=ocr_provider.name,
        provider_version=ocr_provider.version,
        source_text=joined_text,
        detected_language=detected_lang,
        confidence=avg_conf,
        orientation=dom_orientation,
        is_manual_edit=False,
        is_current=True,
        status="valid",
    )
    db.add(new_ocr)
    bubble.status = "needs_review" if avg_conf < settings.LOW_CONFIDENCE_THRESHOLD else "detected"
    bubble.updated_at = utc_now()
    return new_ocr


def rerun_bubble_ocr(
    db: Session,
    bubble_id: str,
    file_store: FileStore,
) -> BubbleResponse:
    bubble = get_bubble(db, bubble_id)
    page = db.get(Page, bubble.page_id)
    if not page:
        raise NotFoundError("Page", bubble.page_id)

    settings = get_settings()
    _execute_single_bubble_ocr(db, page, bubble, file_store)
    invalidate_downstream_runs(db, page.id, ["translation", "typesetting"])
    db.commit()

    bubble = get_bubble(db, bubble.id)
    return _to_bubble_response(bubble, settings.LOW_CONFIDENCE_THRESHOLD)


def reorder_page_bubbles(
    db: Session,
    page_id: str,
    req: BubbleReorderRequest,
) -> PageBubblesResponse:
    page = db.get(Page, page_id)
    if not page:
        raise NotFoundError("Page", page_id)

    existing = {
        b.id: b
        for b in db.scalars(select(Bubble).where(Bubble.page_id == page_id)).all()
    }
    if len(req.orders) != len(existing):
        raise FileValidationError(
            f"Reorder count mismatch. Page has {len(existing)} bubbles, received {len(req.orders)}."
        )

    req_ids = {item.bubble_id for item in req.orders}
    if req_ids != set(existing.keys()):
        raise FileValidationError("Invalid bubble IDs provided in reorder request.")

    orders_vals = [item.reading_order for item in req.orders]
    if set(orders_vals) != set(range(1, len(existing) + 1)):
        raise FileValidationError(
            f"reading_order values must form a contiguous 1..{len(existing)} sequence."
        )

    for item in req.orders:
        b = existing[item.bubble_id]
        b.reading_order = item.reading_order
        b.order_locked = True
        b.updated_at = utc_now()

    invalidate_downstream_runs(db, page_id, ["translation", "typesetting"])
    db.commit()
    return get_page_bubbles(db, page_id)
