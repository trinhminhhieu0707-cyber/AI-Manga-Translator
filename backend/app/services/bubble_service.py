"""
Business logic for Bubbles, OCR history, invalidation, and manual edits (M2a).
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence
from PIL import Image, ImageOps
from sqlalchemy import select, update
from sqlalchemy.orm import Session, selectinload

from app.config import Settings, get_settings
from app.core.exceptions import NotFoundError, FileValidationError, ConflictError
from app.engines.bubble_grouping import LogicalBubble, group_detector_regions
from app.engines.language_detect import check_page_language_mismatch
from app.engines.review_flags import (
    check_low_resolution_warning,
    resolve_bubble_review_state,
)
from app.engines.suggestions import evaluate_text_free_suggestion
from app.engines.tiling import (
    TileDetectionItem,
    compute_tile_windows,
    crop_tile_image,
    is_box_clipped_at_internal_boundary,
    map_tile_bbox_to_original,
    merge_tile_detections,
)
from app.models.asset import Asset
from app.models.base import utc_now
from app.models.bubble import Bubble
from app.models.chapter import Chapter
from app.models.ocr_result import OCRResult
from app.models.page import Page
from app.models.processing_run import ProcessingRun
from app.providers.registry import get_provider_registry
from app.schemas.bubble import (
    MIN_BBOX_SIZE_PX,
    BubbleBatchIgnoreRequest,
    BubbleBatchReviewRequest,
    BubbleBatchTypeRequest,
    BubbleCreateRequest,
    BubbleOCRUpdateRequest,
    BubbleReorderRequest,
    BubbleResponse,
    BubbleSuggestionActionRequest,
    BubbleUpdateRequest,
    OCRResultResponse,
    PageAttachBubblesResponse,
    PageBubblesResponse,
    PanelRegionResponse,
)
from app.storage.file_store import FileStore

_USER_EDITABLE_GEOMETRY_KEYS = frozenset({"bbox", "text_regions"})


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


def _to_bubble_response(
    bubble: Bubble,
    settings: Settings,
    *,
    page_width: Optional[int] = None,
    page_height: Optional[int] = None,
) -> BubbleResponse:
    ocr_list = list(bubble.ocr_results or [])
    current_ocr = next((o for o in reversed(ocr_list) if o.is_current), None)
    if current_ocr is None and ocr_list:
        current_ocr = ocr_list[-1]

    ocr_invalidated = current_ocr is not None and current_ocr.status == "invalidated"
    geom = bubble.geometry or {}
    crop_boxes = geom.get("text_regions") or ([geom["bbox"]] if "bbox" in geom else None)
    needs_review, reasons, is_punct_only = resolve_bubble_review_state(
        bubble_type=bubble.bubble_type,
        bubble_status=bubble.status,
        source_class=geom.get("source_class"),
        det_confidence=bubble.confidence,
        is_manual_bubble=bubble.is_manual,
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
    low_conf = ("ocr_low" in reasons) or ("detection_low" in reasons)
    if bubble.status == "reviewed" and not ocr_invalidated:
        effective_status = "reviewed"
    elif needs_review or ocr_invalidated:
        effective_status = "needs_review"
    elif bubble.status == "needs_review":
        effective_status = "manual" if bubble.is_manual else "detected"
    else:
        effective_status = bubble.status

    pw = page_width if page_width is not None else (bubble.page.width if getattr(bubble, "page", None) else None)
    ph = page_height if page_height is not None else (bubble.page.height if getattr(bubble, "page", None) else None)
    suggestion_dismissed = bool(geom.get("suggestion_dismissed", False))
    suggestion = evaluate_text_free_suggestion(
        bubble_type=bubble.bubble_type,
        source_class=geom.get("source_class"),
        is_ignored=getattr(bubble, "is_ignored", False),
        suggestion_dismissed=suggestion_dismissed,
        ocr_text=current_ocr.source_text if current_ocr else None,
        ocr_confidence=current_ocr.confidence if current_ocr else None,
        ocr_status=current_ocr.status if current_ocr else None,
        bbox=geom.get("bbox"),
        crop_boxes=crop_boxes,
        page_width=pw,
        page_height=ph,
        settings=settings,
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
        status=effective_status,
        is_manual=bubble.is_manual,
        order_locked=bubble.order_locked,
        is_ignored=getattr(bubble, "is_ignored", False),
        low_confidence=low_conf,
        needs_review=needs_review,
        is_punctuation_only=is_punct_only,
        review_reasons=reasons,
        suggested_type=suggestion.suggested_type if suggestion else None,  # type: ignore[arg-type]
        suggestion_label=suggestion.suggestion_label if suggestion else None,
        suggestion_dismissed=suggestion_dismissed,
        ocr_invalidated=ocr_invalidated,
        current_ocr=_to_ocr_response(current_ocr) if current_ocr else None,
        ocr_history_count=len(ocr_list),
        ocr_history=[_to_ocr_response(o) for o in reversed(ocr_list)],
        created_at=bubble.created_at,
        updated_at=bubble.updated_at,
    )


def invalidate_downstream_runs(
    db: Session,
    page_id: str,
    stage_names: List[str],
) -> None:
    """Mark specified processing_runs (and active inpainted/mask assets) on a page as invalidated."""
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

    if "inpainting" in stage_names:
        active_assets = list(
            db.scalars(
                select(Asset).where(
                    Asset.page_id == page_id,
                    Asset.asset_type.in_(["inpainted", "mask"]),
                    Asset.status == "active",
                )
            ).all()
        )
        for asset in active_assets:
            asset.status = "invalidated"
            meta = dict(asset.metadata_json or {})
            meta["invalidated_reason"] = "downstream_stage_invalidated"
            meta["invalidated_at"] = utc_now().isoformat()
            asset.metadata_json = meta


def invalidate_bubble_ocr(db: Session, bubble_id: str) -> None:
    """Invalidate existing OCR results for a bubble and downstream OCR/translation runs."""
    stmt = (
        update(OCRResult)
        .where(OCRResult.bubble_id == bubble_id, OCRResult.status == "valid")
        .values(status="invalidated")
    )
    db.execute(stmt)


def get_page_bubbles(db: Session, page_id: str) -> PageBubblesResponse:
    page = db.scalar(
        select(Page)
        .options(selectinload(Page.chapter).selectinload(Chapter.project))
        .where(Page.id == page_id)
    )
    if not page:
        raise NotFoundError("Page", page_id)

    settings = get_settings()
    stmt = (
        select(Bubble)
        .options(selectinload(Bubble.ocr_results))
        .where(Bubble.page_id == page_id)
        .order_by(Bubble.reading_order.asc(), Bubble.created_at.asc())
        .execution_options(populate_existing=True)
    )
    bubbles = list(db.scalars(stmt).all())
    responses = [
        _to_bubble_response(b, settings, page_width=page.width, page_height=page.height)
        for b in bubbles
    ]

    needs_review_count = sum(
        1 for r in responses if not r.is_ignored and (r.needs_review or r.ocr_invalidated)
    )

    low_res_warn = check_low_resolution_warning(
        page.width, page.height, settings.LOW_RESOLUTION_LONG_EDGE_THRESHOLD
    )
    warnings: List[str] = [low_res_warn] if low_res_warn else []

    panel_split_used = False
    panel_split_fallback = False
    panel_split_reason: Optional[str] = None
    panel_split_confidence: Optional[str] = None
    panels_data: List[PanelRegionResponse] = []
    ro_run = db.scalar(
        select(ProcessingRun)
        .where(
            ProcessingRun.page_id == page_id,
            ProcessingRun.stage_name == "reading_order",
            ProcessingRun.status.in_(["completed", "cached"]),
        )
        .order_by(ProcessingRun.completed_at.desc(), ProcessingRun.started_at.desc())
        .limit(1)
    )
    if ro_run and ro_run.output_ref:
        try:
            import json
            ref = json.loads(ro_run.output_ref)
            panel_split_used = bool(ref.get("panel_split_used", False))
            panel_split_fallback = bool(ref.get("panel_split_fallback", False))
            panel_split_reason = ref.get("panel_split_reason")
            panel_split_confidence = ref.get("panel_split_confidence")
            for p in ref.get("panels", []):
                panels_data.append(
                    PanelRegionResponse(
                        panel_id=str(p["panel_id"]),
                        order=int(p["order"]),
                        bbox=[float(v) for v in p["bbox"]],
                    )
                )
            if panel_split_fallback and panel_split_reason:
                warnings.append(f"Panel split fallback ({panel_split_reason}); used geometric heuristic.")
            elif panel_split_confidence == "relaxed":
                warnings.append("Panel split used relaxed gutter matching; verify panel boundaries.")
        except Exception:
            pass

    ignored_count = sum(1 for b in bubbles if getattr(b, "is_ignored", False))
    punctuation_only_count = sum(
        1
        for r in responses
        if not r.is_ignored
        and r.is_punctuation_only
        and not r.needs_review
        and not r.ocr_invalidated
    )
    suggested_count = sum(1 for r in responses if r.suggested_type is not None)

    project_source_lang = (
        page.chapter.project.source_language
        if getattr(page, "chapter", None) and getattr(page.chapter, "project", None)
        else None
    )
    ocr_texts_for_lang_check = [
        r.current_ocr.source_text
        for r in responses
        if not r.is_ignored
        and r.current_ocr is not None
        and r.current_ocr.status == "valid"
        and r.current_ocr.source_text
    ]
    language_mismatch_warning = (
        check_page_language_mismatch(
            ocr_texts_for_lang_check,
            project_source_lang or "",
            page_detected_language=page.detected_source_language,
        )
        if project_source_lang
        else None
    )

    return PageBubblesResponse(
        page_id=page.id,
        project_source_language=project_source_lang,
        detected_source_language=page.detected_source_language,
        language_mismatch_warning=language_mismatch_warning,
        low_ocr_confidence_threshold=settings.LOW_OCR_CONFIDENCE_THRESHOLD,
        low_detection_score_threshold=settings.LOW_DETECTION_SCORE_THRESHOLD,
        low_resolution=low_res_warn is not None,
        low_resolution_warning=low_res_warn,
        panel_split_used=panel_split_used,
        panel_split_fallback=panel_split_fallback,
        panel_split_reason=panel_split_reason,
        panel_split_confidence=panel_split_confidence,
        panels=panels_data,
        warnings=warnings,
        total_count=len(responses),
        needs_review_count=needs_review_count,
        punctuation_only_count=punctuation_only_count,
        ignored_count=ignored_count,
        suggested_count=suggested_count,
        bubbles=responses,
    )


def get_bubble(db: Session, bubble_id: str) -> Bubble:
    stmt = (
        select(Bubble)
        .options(selectinload(Bubble.ocr_results), selectinload(Bubble.page))
        .where(Bubble.id == bubble_id)
        .execution_options(populate_existing=True)
    )
    bubble = db.scalar(stmt)
    if not bubble:
        raise NotFoundError("Bubble", bubble_id)
    return bubble


def _clamp_bbox_to_page(bbox: Any, page_width: int, page_height: int) -> List[float]:
    x1 = max(0.0, min(float(page_width), float(bbox[0])))
    y1 = max(0.0, min(float(page_height), float(bbox[1])))
    x2 = max(0.0, min(float(page_width), float(bbox[2])))
    y2 = max(0.0, min(float(page_height), float(bbox[3])))
    if (x2 - x1) < MIN_BBOX_SIZE_PX or (y2 - y1) < MIN_BBOX_SIZE_PX:
        raise FileValidationError(
            f"Bubble bbox must overlap page bounds (0..{page_width}, 0..{page_height}) "
            f"with size >= {MIN_BBOX_SIZE_PX:g}x{MIN_BBOX_SIZE_PX:g}px."
        )
    return [round(x1, 2), round(y1, 2), round(x2, 2), round(y2, 2)]


def _normalize_geometry_to_page(
    geometry: Dict[str, Any],
    page_width: int,
    page_height: int,
    *,
    reset_text_regions_if_missing: bool = True,
) -> Dict[str, Any]:
    geom = dict(geometry)
    clamped_bbox = _clamp_bbox_to_page(geom["bbox"], page_width, page_height)
    geom["bbox"] = clamped_bbox
    if geom.get("bubble_bbox") is not None:
        try:
            geom["bubble_bbox"] = _clamp_bbox_to_page(geom["bubble_bbox"], page_width, page_height)
        except FileValidationError:
            geom["bubble_bbox"] = list(clamped_bbox)

    raw_regions = geom.get("text_regions")
    if isinstance(raw_regions, list) and raw_regions:
        clamped_regions: List[List[float]] = []
        for reg in raw_regions:
            if isinstance(reg, (list, tuple)) and len(reg) == 4:
                rx1 = max(0.0, min(float(page_width), float(reg[0])))
                ry1 = max(0.0, min(float(page_height), float(reg[1])))
                rx2 = max(0.0, min(float(page_width), float(reg[2])))
                ry2 = max(0.0, min(float(page_height), float(reg[3])))
                if (rx2 - rx1) >= 1.0 and (ry2 - ry1) >= 1.0:
                    clamped_regions.append([round(rx1, 2), round(ry1, 2), round(rx2, 2), round(ry2, 2)])
        geom["text_regions"] = clamped_regions if clamped_regions else [clamped_bbox]
    elif reset_text_regions_if_missing:
        geom["text_regions"] = [clamped_bbox]
    return geom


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

    user_geom: Dict[str, Any] = {"bbox": req.geometry["bbox"]}
    if "text_regions" in req.geometry:
        user_geom["text_regions"] = req.geometry["text_regions"]
    geom = _normalize_geometry_to_page(user_geom, page.width, page.height)
    geom["source_class"] = "manual"
    geom["bubble_bbox"] = None

    bubble = Bubble(
        page_id=page_id,
        bubble_type=req.bubble_type,
        geometry=geom,
        reading_order=next_order,
        confidence=1.0,
        status="manual",
        is_manual=True,
        order_locked=req.reading_order is not None,
        is_ignored=req.is_ignored,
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
        sync_bubble_review_state(bubble, settings, ocr_result=ocr)
    elif req.run_ocr and file_store is not None:
        _execute_single_bubble_ocr(db, page, bubble, file_store)
    else:
        sync_bubble_review_state(bubble, settings, use_ocr=False)

    # Adding a bubble invalidates downstream reading_order/inpainting/translation/typeset caches
    invalidate_downstream_runs(db, page_id, ["reading_order", "inpainting", "translation", "typesetting"])

    db.commit()
    db.expire(bubble)
    bubble = get_bubble(db, bubble.id)
    return _to_bubble_response(bubble, settings)


def sync_bubble_review_state(
    bubble: Bubble,
    settings: Settings,
    *,
    ocr_result: Optional[OCRResult] = None,
    use_ocr: bool = True,
    force_unreviewed: bool = False,
    update_status: bool = True,
) -> tuple[bool, List[str], bool]:
    """
    Single shared write-path helper that calls resolve_bubble_review_state,
    syncs geometry['review_reasons'], and updates Bubble.status consistently.
    """
    geom = dict(bubble.geometry or {})
    cur_ocr = ocr_result
    if cur_ocr is None and use_ocr:
        ocr_list = list(bubble.ocr_results or [])
        cur_ocr = next((o for o in reversed(ocr_list) if o.is_current), None)
        if cur_ocr is None and ocr_list:
            cur_ocr = ocr_list[-1]

    crop_boxes = geom.get("text_regions") or ([geom["bbox"]] if "bbox" in geom else None)
    effective_status_in = "detected" if force_unreviewed else bubble.status
    needs_review, reasons, is_punct = resolve_bubble_review_state(
        bubble_type=bubble.bubble_type,
        bubble_status=effective_status_in,
        source_class=geom.get("source_class"),
        det_confidence=float(bubble.confidence or 0.0),
        is_manual_bubble=bubble.is_manual,
        ocr_text=cur_ocr.source_text if (use_ocr and cur_ocr is not None) else None,
        ocr_confidence=cur_ocr.confidence if (use_ocr and cur_ocr is not None) else None,
        ocr_is_manual_edit=cur_ocr.is_manual_edit if (use_ocr and cur_ocr is not None) else False,
        ocr_status=cur_ocr.status if (use_ocr and cur_ocr is not None) else None,
        low_det_threshold=settings.LOW_DETECTION_SCORE_THRESHOLD,
        low_ocr_threshold=settings.resolve_low_ocr_threshold(
            cur_ocr.provider if (use_ocr and cur_ocr is not None) else None
        ),
        crop_boxes=crop_boxes,
        punctuation_chars=settings.OCR_PUNCTUATION_ONLY_CHARS,
        ocr_provider=cur_ocr.provider if (use_ocr and cur_ocr is not None) else None,
    )
    geom["review_reasons"] = reasons
    bubble.geometry = geom

    if update_status:
        ocr_invalidated = use_ocr and cur_ocr is not None and cur_ocr.status == "invalidated"
        if effective_status_in == "reviewed" and not ocr_invalidated:
            bubble.status = "reviewed"
        elif needs_review or ocr_invalidated:
            bubble.status = "needs_review"
        else:
            bubble.status = "manual" if bubble.is_manual else "detected"

    return needs_review, reasons, is_punct


def _apply_bubble_type_update(
    bubble: Bubble,
    new_type: str,
    settings: Settings,
    *,
    recompute_status: bool = True,
) -> bool:
    """Apply bubble_type update, clear text_free source_class if reclassified, and refresh review flags."""
    if new_type == bubble.bubble_type:
        return False

    bubble.bubble_type = new_type
    geom = dict(bubble.geometry or {})
    if new_type != "unknown" and geom.get("source_class") == "text_free":
        geom["source_class"] = "manual_reclassified"
        geom.pop("suggestion_dismissed", None)
    bubble.geometry = geom

    sync_bubble_review_state(bubble, settings, update_status=recompute_status)
    return True


def _box_intersection_area(box_a: Sequence[float], box_b: Sequence[float]) -> float:
    ix1 = max(float(box_a[0]), float(box_b[0]))
    iy1 = max(float(box_a[1]), float(box_b[1]))
    ix2 = min(float(box_a[2]), float(box_b[2]))
    iy2 = min(float(box_a[3]), float(box_b[3]))
    return max(0.0, ix2 - ix1) * max(0.0, iy2 - iy1)


def _box_iou(box_a: Sequence[float], box_b: Sequence[float]) -> float:
    inter = _box_intersection_area(box_a, box_b)
    if inter <= 0.0:
        return 0.0
    area_a = max(0.0, float(box_a[2]) - float(box_a[0])) * max(0.0, float(box_a[3]) - float(box_a[1]))
    area_b = max(0.0, float(box_b[2]) - float(box_b[0])) * max(0.0, float(box_b[3]) - float(box_b[1]))
    union = area_a + area_b - inter
    return inter / union if union > 0.0 else 0.0


def _bbox_stays_within_bubble(
    new_bbox: Sequence[float],
    old_bubble_bbox: Sequence[float],
    min_overlap_ratio: float,
) -> bool:
    """
    Keep an existing bubble_bbox link ONLY when:
    (1) the center of new_bbox lies inside old_bubble_bbox, AND
    (2) intersection(new_bbox, old_bubble_bbox) / area(new_bbox) >= min_overlap_ratio.
    """
    if len(new_bbox) < 4 or len(old_bubble_bbox) < 4:
        return False
    nx1, ny1, nx2, ny2 = (float(v) for v in new_bbox[:4])
    ox1, oy1, ox2, oy2 = (float(v) for v in old_bubble_bbox[:4])
    area_new = max(0.0, nx2 - nx1) * max(0.0, ny2 - ny1)
    if area_new <= 0.0:
        return False
    cx = (nx1 + nx2) * 0.5
    cy = (ny1 + ny2) * 0.5
    if not (ox1 <= cx <= ox2 and oy1 <= cy <= oy2):
        return False
    inter = _box_intersection_area((nx1, ny1, nx2, ny2), (ox1, oy1, ox2, oy2))
    return (inter / area_new) >= float(min_overlap_ratio)


def update_bubble(
    db: Session,
    bubble_id: str,
    req: BubbleUpdateRequest,
) -> BubbleResponse:
    bubble = get_bubble(db, bubble_id)
    page = db.get(Page, bubble.page_id)
    settings = get_settings()

    geometry_changed = False
    if req.geometry is not None:
        old_geom = dict(bubble.geometry or {})
        user_geom: Dict[str, Any] = {"bbox": req.geometry["bbox"]}
        if "text_regions" in req.geometry:
            user_geom["text_regions"] = req.geometry["text_regions"]
        norm_user = (
            _normalize_geometry_to_page(user_geom, page.width, page.height)
            if page is not None
            else dict(user_geom)
        )
        if "text_regions" not in user_geom:
            norm_user["text_regions"] = [norm_user["bbox"]]

        # MERGE onto existing geometry so protected detector/panel fields survive user bbox edits
        merged_geom = dict(old_geom)
        merged_geom["bbox"] = norm_user["bbox"]
        merged_geom["text_regions"] = norm_user["text_regions"]

        old_bb = old_geom.get("bubble_bbox")
        if isinstance(old_bb, (list, tuple)) and len(old_bb) >= 4 and not merged_geom.get("manual_no_bubble"):
            clamped_old_bb = (
                _clamp_bbox_to_page(old_bb, page.width, page.height)
                if page is not None
                else [round(float(v), 2) for v in old_bb[:4]]
            )
            if _bbox_stays_within_bubble(
                merged_geom["bbox"],
                clamped_old_bb,
                settings.INPAINT_MANUAL_BUBBLE_MIN_OVERLAP_RATIO,
            ):
                merged_geom["bubble_bbox"] = clamped_old_bb
            else:
                merged_geom["bubble_bbox"] = None
                merged_geom["source_class"] = "manual"
        else:
            merged_geom["bubble_bbox"] = None
            if merged_geom.get("source_class") is None:
                merged_geom["source_class"] = "manual"

        if merged_geom != old_geom:
            bubble.geometry = merged_geom
            bubble.is_manual = True
            geometry_changed = True

    type_changed = False
    if req.bubble_type is not None:
        type_changed = _apply_bubble_type_update(
            bubble,
            req.bubble_type,
            settings,
            recompute_status=(req.status is None and not geometry_changed),
        )

    if req.suggestion_dismissed is not None:
        geom = dict(bubble.geometry or {})
        if req.suggestion_dismissed:
            geom["suggestion_dismissed"] = True
        else:
            geom.pop("suggestion_dismissed", None)
        bubble.geometry = geom

    ignored_changed = req.is_ignored is not None and req.is_ignored != bubble.is_ignored

    if req.reading_order is not None:
        bubble.reading_order = req.reading_order
        bubble.order_locked = True
    if req.order_locked is not None:
        bubble.order_locked = req.order_locked
    if req.is_ignored is not None:
        bubble.is_ignored = req.is_ignored

    if geometry_changed:
        # Spec v3 Section 5.1: editing geometry invalidates OCR + downstream stages for this bubble
        invalidate_bubble_ocr(db, bubble.id)
        db.flush()
        db.expire(bubble, ["ocr_results"])
        invalidate_downstream_runs(
            db,
            bubble.page_id,
            ["ocr", "reading_order", "inpainting", "translation", "typesetting"],
        )
    elif type_changed or ignored_changed:
        invalidate_downstream_runs(db, bubble.page_id, ["inpainting", "translation", "typesetting"])
        if ignored_changed and bubble.is_ignored is False:
            from app.services.translation_service import mark_bubble_translations_stale
            mark_bubble_translations_stale(db, bubble.id)
    elif req.reading_order is not None:
        invalidate_downstream_runs(db, bubble.page_id, ["translation", "typesetting"])

    if req.status is not None:
        bubble.status = req.status
        sync_bubble_review_state(bubble, settings, update_status=False)
    elif geometry_changed:
        sync_bubble_review_state(bubble, settings, force_unreviewed=True)

    bubble.updated_at = utc_now()

    db.commit()
    db.expire(bubble)
    bubble = get_bubble(db, bubble.id)
    return _to_bubble_response(bubble, settings)


def delete_bubble(db: Session, bubble_id: str) -> None:
    bubble = get_bubble(db, bubble_id)
    page_id = bubble.page_id
    db.delete(bubble)
    db.flush()

    remaining = list(
        db.scalars(
            select(Bubble)
            .where(Bubble.page_id == page_id)
            .order_by(Bubble.reading_order.asc(), Bubble.created_at.asc())
        ).all()
    )
    for idx, rem in enumerate(remaining, start=1):
        if rem.reading_order != idx:
            rem.reading_order = idx
            rem.updated_at = utc_now()

    invalidate_downstream_runs(db, page_id, ["reading_order", "inpainting", "translation", "typesetting"])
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
    sync_bubble_review_state(bubble, get_settings(), ocr_result=new_ocr)
    bubble.updated_at = utc_now()

    # Spec v3 Section 5.1: editing OCR text invalidates downstream translation/typeset
    invalidate_downstream_runs(db, bubble.page_id, ["translation", "typesetting"])
    from app.services.translation_service import mark_bubble_translations_stale
    mark_bubble_translations_stale(db, bubble.id)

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
    ocr_health = ocr_provider.healthcheck()
    if ocr_provider.status != "IMPLEMENTED":
        raise ConflictError(f"OCR provider '{ocr_provider.name}' for '{lang_hint}' is NOT_IMPLEMENTED.")
    if not ocr_health.model_downloaded:
        raise ConflictError(
            f"OCR model weights not found for '{ocr_provider.name}'. {ocr_health.message}"
        )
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
    sync_bubble_review_state(
        bubble,
        settings,
        ocr_result=new_ocr,
        force_unreviewed=True,
    )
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
    from app.services.translation_service import mark_bubble_translations_stale
    mark_bubble_translations_stale(db, bubble.id)
    db.commit()
    db.expire(bubble)
    bubble = get_bubble(db, bubble.id)
    return _to_bubble_response(bubble, settings)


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


def batch_ignore_page_bubbles(
    db: Session,
    page_id: str,
    req: BubbleBatchIgnoreRequest,
) -> PageBubblesResponse:
    page = db.get(Page, page_id)
    if not page:
        raise NotFoundError("Page", page_id)

    unique_ids = list(dict.fromkeys(req.bubble_ids))
    existing = {
        b.id: b
        for b in db.scalars(
            select(Bubble).where(Bubble.page_id == page_id, Bubble.id.in_(unique_ids))
        ).all()
    }
    if len(existing) != len(unique_ids):
        missing = [bid for bid in unique_ids if bid not in existing]
        raise FileValidationError(
            f"Invalid bubble IDs for page '{page_id}': {', '.join(missing[:5])}"
        )

    now = utc_now()
    from app.services.translation_service import mark_bubble_translations_stale
    for bid in unique_ids:
        b = existing[bid]
        was_ignored = b.is_ignored
        b.is_ignored = req.is_ignored
        b.updated_at = now
        if was_ignored and not req.is_ignored:
            mark_bubble_translations_stale(db, b.id)

    invalidate_downstream_runs(db, page_id, ["inpainting", "translation", "typesetting"])
    db.commit()
    return get_page_bubbles(db, page_id)


def _load_validated_page_bubbles(
    db: Session,
    page_id: str,
    bubble_ids: Optional[List[str]] = None,
) -> tuple[Page, List[Bubble]]:
    page = db.get(Page, page_id)
    if not page:
        raise NotFoundError("Page", page_id)

    all_bubbles = list(
        db.scalars(
            select(Bubble)
            .options(selectinload(Bubble.ocr_results))
            .where(Bubble.page_id == page_id)
            .order_by(Bubble.reading_order.asc(), Bubble.created_at.asc())
        ).all()
    )
    if bubble_ids is None:
        return page, all_bubbles

    by_id = {b.id: b for b in all_bubbles}
    unique_ids = list(dict.fromkeys(bubble_ids))
    missing = [bid for bid in unique_ids if bid not in by_id]
    if missing:
        raise FileValidationError(
            f"Invalid bubble IDs for page '{page_id}': {', '.join(missing[:5])}"
        )
    return page, [by_id[bid] for bid in unique_ids]


def batch_update_bubble_types(
    db: Session,
    page_id: str,
    req: BubbleBatchTypeRequest,
) -> PageBubblesResponse:
    """
    Bulk update bubble_type for selected non-ignored bubbles.
    Strictly skips bubbles with is_ignored=True and invalidates inpainting/downstream
    stages whenever at least one bubble type actually changes.
    """
    settings = get_settings()
    _page, targets = _load_validated_page_bubbles(db, page_id, req.bubble_ids)
    now = utc_now()
    changed_count = 0

    for b in targets:
        if getattr(b, "is_ignored", False):
            continue
        if _apply_bubble_type_update(b, req.bubble_type, settings, recompute_status=True):
            b.updated_at = now
            changed_count += 1

    if changed_count > 0:
        invalidate_downstream_runs(db, page_id, ["inpainting", "translation", "typesetting"])
    db.commit()
    return get_page_bubbles(db, page_id)


def batch_review_bubbles(
    db: Session,
    page_id: str,
    req: BubbleBatchReviewRequest,
) -> PageBubblesResponse:
    """
    Explicitly mark (or unmark) selected non-ignored bubbles as 'reviewed' by user action.
    Never called automatically by detection or OCR stages.
    """
    settings = get_settings()
    _page, targets = _load_validated_page_bubbles(db, page_id, req.bubble_ids)
    now = utc_now()

    for b in targets:
        if getattr(b, "is_ignored", False):
            continue
        if req.reviewed:
            b.status = "reviewed"
            sync_bubble_review_state(b, settings, update_status=False)
        else:
            sync_bubble_review_state(b, settings, force_unreviewed=True)
        b.updated_at = now

    db.commit()
    return get_page_bubbles(db, page_id)


def handle_page_suggestions(
    db: Session,
    page_id: str,
    req: BubbleSuggestionActionRequest,
) -> PageBubblesResponse:
    """
    Accept or dismiss text_free narrative/speech suggestions explicitly triggered by the user.
    Accepting converts qualifying non-ignored suggestions to target type and invalidates inpainting;
    dismissing records suggestion_dismissed=True without altering bubble_type or inpaint cache.
    """
    settings = get_settings()
    page, targets = _load_validated_page_bubbles(db, page_id, req.bubble_ids)
    target_type = req.bubble_type or settings.SUGGESTION_DEFAULT_TARGET_TYPE
    now = utc_now()
    type_changed_count = 0

    for b in targets:
        if getattr(b, "is_ignored", False):
            continue
        geom = dict(b.geometry or {})
        ocr_list = list(b.ocr_results or [])
        cur_ocr = next((o for o in reversed(ocr_list) if o.is_current), ocr_list[-1] if ocr_list else None)
        crop_boxes = geom.get("text_regions") or ([geom["bbox"]] if "bbox" in geom else None)
        is_suggested = (
            evaluate_text_free_suggestion(
                bubble_type=b.bubble_type,
                source_class=geom.get("source_class"),
                is_ignored=bool(getattr(b, "is_ignored", False)),
                suggestion_dismissed=bool(geom.get("suggestion_dismissed", False)),
                ocr_text=cur_ocr.source_text if cur_ocr else None,
                ocr_confidence=cur_ocr.confidence if cur_ocr else None,
                ocr_status=cur_ocr.status if cur_ocr else None,
                bbox=geom.get("bbox"),
                crop_boxes=crop_boxes,
                page_width=page.width,
                page_height=page.height,
                settings=settings,
            )
            is not None
        )

        if req.action == "accept":
            if not is_suggested:
                continue
            if _apply_bubble_type_update(b, target_type, settings, recompute_status=True):
                b.updated_at = now
                type_changed_count += 1
        elif req.action == "dismiss":
            if req.bubble_ids is None and not is_suggested:
                continue
            if not geom.get("suggestion_dismissed"):
                geom["suggestion_dismissed"] = True
                b.geometry = geom
                b.updated_at = now

    if type_changed_count > 0:
        invalidate_downstream_runs(db, page_id, ["inpainting", "translation", "typesetting"])
    db.commit()
    return get_page_bubbles(db, page_id)


def _detect_page_logical_bubbles(
    page: Page,
    settings: Settings,
    file_store: FileStore,
    *,
    check_cancelled: Optional[Any] = None,
    progress_callback: Optional[Any] = None,
) -> List[LogicalBubble]:
    """Run configured detection + grouping on a page image to inspect detected balloon boxes."""
    image_path = file_store.from_relative_path(page.original_path)
    if not image_path.exists():
        raise FileValidationError(f"Original image missing on disk for page '{page.id}'.")

    provider = get_provider_registry().get_detection(settings.DETECTION_PROVIDER)
    with Image.open(image_path) as raw_img:
        rgb_img = ImageOps.exif_transpose(raw_img).convert("RGB")
        try:
            width, height = rgb_img.size
            tiles = compute_tile_windows(
                width=width,
                height=height,
                trigger_height=settings.TILE_TRIGGER_HEIGHT,
                tile_height=settings.TILE_HEIGHT,
                overlap=settings.TILE_OVERLAP,
            )
            raw_items: List[TileDetectionItem] = []
            total_tiles = max(1, len(tiles))
            for idx_t, tile in enumerate(tiles, start=1):
                if check_cancelled and check_cancelled():
                    raise RuntimeError("ATTACH_CANCELLED")
                if progress_callback:
                    progress_callback("ATTACH_DETECTING", 15 + int((idx_t - 1) / total_tiles * 55))
                tile_img = crop_tile_image(rgb_img, tile)
                try:
                    regions = provider.detect(tile_img)
                finally:
                    if tile_img is not rgb_img:
                        tile_img.close()
                for reg in regions:
                    raw_items.append(
                        TileDetectionItem(
                            bbox=map_tile_bbox_to_original(reg.bbox, tile),
                            region_type=reg.region_type,
                            score=reg.score,
                            tile_index=tile.index,
                            clipped=is_box_clipped_at_internal_boundary(
                                reg.bbox, tile, full_height=height, margin=6.0
                            ),
                            metadata=reg.metadata,
                        )
                    )
        finally:
            rgb_img.close()

    merged_items = merge_tile_detections(raw_items)
    payload = [
        {"bbox": list(m.bbox), "region_type": m.region_type, "score": m.score}
        for m in merged_items
    ]
    reading_dir = getattr(getattr(page, "chapter", None), "reading_direction", "rtl") or "rtl"
    default_lang = page.detected_source_language or settings.DEFAULT_SOURCE_LANGUAGE
    if default_lang == "auto":
        default_lang = "ja"
    if progress_callback:
        progress_callback("ATTACH_MATCHING", 80)
    return group_detector_regions(payload, reading_direction=reading_dir, default_lang=default_lang)


def _match_logical_bubble_for_reattach(
    bbox: Sequence[float],
    logical_bubbles: Sequence[LogicalBubble],
    settings: Settings,
) -> Optional[LogicalBubble]:
    best_lb: Optional[LogicalBubble] = None
    best_score = -1.0
    for lb in logical_bubbles:
        if lb.bubble_bbox is None:
            continue
        if not _bbox_stays_within_bubble(
            bbox,
            lb.bubble_bbox,
            settings.INPAINT_MANUAL_BUBBLE_MIN_OVERLAP_RATIO,
        ):
            continue
        iou = max(_box_iou(bbox, lb.bubble_bbox), _box_iou(bbox, lb.bbox))
        if iou < settings.INPAINT_REATTACH_MIN_IOU:
            continue
        if iou > best_score:
            best_score = iou
            best_lb = lb
    return best_lb


def detach_bubble_from_frame(
    db: Session,
    bubble_id: str,
) -> BubbleResponse:
    """Explicitly mark a bubble frame as not belonging to any speech balloon (manual_no_bubble)."""
    bubble = get_bubble(db, bubble_id)
    settings = get_settings()

    geom = dict(bubble.geometry or {})
    geom["bubble_bbox"] = None
    geom["source_class"] = "manual"
    geom["manual_no_bubble"] = True
    bubble.geometry = geom
    bubble.is_manual = True
    sync_bubble_review_state(bubble, settings)
    bubble.updated_at = utc_now()

    invalidate_downstream_runs(db, bubble.page_id, ["inpainting", "translation", "typesetting"])
    db.commit()
    db.expire(bubble)
    bubble = get_bubble(db, bubble.id)
    return _to_bubble_response(bubble, settings)


def attach_bubble_to_detected_frame(
    db: Session,
    bubble_id: str,
    file_store: FileStore,
    *,
    check_cancelled: Optional[Any] = None,
    progress_callback: Optional[Any] = None,
) -> BubbleResponse:
    """Restore bubble_bbox + source_class for a broken single speech/narration frame by matching detector output."""
    bubble = get_bubble(db, bubble_id)
    if bubble.bubble_type not in ("speech", "narration"):
        raise ConflictError("Chỉ có thể gắn lại bóng thoại cho khung loại 'speech' hoặc 'narration'.")

    page = db.get(Page, bubble.page_id)
    if not page:
        raise NotFoundError("Page", bubble.page_id)

    settings = get_settings()
    bbox = (bubble.geometry or {}).get("bbox")
    if not bbox or len(bbox) < 4:
        raise FileValidationError("Bubble missing valid geometry.bbox.")

    logical_bubbles = _detect_page_logical_bubbles(
        page,
        settings,
        file_store,
        check_cancelled=check_cancelled,
        progress_callback=progress_callback,
    )
    matched = _match_logical_bubble_for_reattach(bbox, logical_bubbles, settings)
    if matched is None or matched.bubble_bbox is None:
        raise ConflictError(
            "Không tìm thấy bóng thoại phù hợp từ kết quả nhận diện để gắn lại cho khung này."
        )

    geom = dict(bubble.geometry or {})
    geom["bubble_bbox"] = [round(float(v), 2) for v in matched.bubble_bbox]
    geom["source_class"] = matched.source_class
    geom.pop("manual_no_bubble", None)
    bubble.geometry = geom
    sync_bubble_review_state(bubble, settings)
    bubble.updated_at = utc_now()

    invalidate_downstream_runs(db, bubble.page_id, ["inpainting", "translation", "typesetting"])
    db.commit()
    db.expire(bubble)
    bubble = get_bubble(db, bubble.id)
    return _to_bubble_response(bubble, settings)


def attach_page_bubbles_to_detected_frames(
    db: Session,
    page_id: str,
    file_store: FileStore,
    *,
    check_cancelled: Optional[Any] = None,
    progress_callback: Optional[Any] = None,
) -> PageAttachBubblesResponse:
    """Match all speech/narration frames lacking bubble_bbox on a page against fresh detector results."""
    page = db.get(Page, page_id)
    if not page:
        raise NotFoundError("Page", page_id)

    settings = get_settings()
    all_bubbles = list(
        db.scalars(
            select(Bubble)
            .options(selectinload(Bubble.ocr_results))
            .where(Bubble.page_id == page_id)
            .order_by(Bubble.reading_order.asc(), Bubble.created_at.asc())
        ).all()
    )

    candidates: List[Bubble] = []
    skipped_count = 0
    for b in all_bubbles:
        geom = b.geometry or {}
        if b.bubble_type not in ("speech", "narration") or getattr(b, "is_ignored", False):
            skipped_count += 1
            continue
        if geom.get("bubble_bbox") is not None or geom.get("manual_no_bubble"):
            skipped_count += 1
            continue
        candidates.append(b)

    attached_ids: List[str] = []
    unmatched_count = 0
    if candidates:
        logical_bubbles = _detect_page_logical_bubbles(
            page,
            settings,
            file_store,
            check_cancelled=check_cancelled,
            progress_callback=progress_callback,
        )
        now = utc_now()
        for b in candidates:
            bbox = (b.geometry or {}).get("bbox")
            matched = _match_logical_bubble_for_reattach(bbox, logical_bubbles, settings) if bbox else None
            if matched is None or matched.bubble_bbox is None:
                unmatched_count += 1
                continue
            geom = dict(b.geometry or {})
            geom["bubble_bbox"] = [round(float(v), 2) for v in matched.bubble_bbox]
            geom["source_class"] = matched.source_class
            geom.pop("manual_no_bubble", None)
            b.geometry = geom
            sync_bubble_review_state(b, settings)
            b.updated_at = now
            attached_ids.append(b.id)

        if attached_ids:
            invalidate_downstream_runs(db, page_id, ["inpainting", "translation", "typesetting"])
        db.commit()

    page_state = get_page_bubbles(db, page_id)
    return PageAttachBubblesResponse(
        page_id=page_id,
        attached_count=len(attached_ids),
        unmatched_count=unmatched_count,
        skipped_count=skipped_count,
        attached_bubble_ids=attached_ids,
        bubbles=page_state.bubbles,
    )
