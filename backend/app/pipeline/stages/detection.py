"""Detection stage: run DetectionProvider per tile, stitch overlaps, group bubbles, and persist."""

from __future__ import annotations

import json
from typing import Dict, List, Optional, Tuple
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.config import Settings
from app.core.logging import get_logger
from app.engines.bubble_grouping import group_detector_regions
from app.engines.tiling import (
    TileDetectionItem,
    compute_iou,
    crop_tile_image,
    is_box_clipped_at_internal_boundary,
    map_tile_bbox_to_original,
    merge_tile_detections,
)
from app.models.base import utc_now
from app.models.bubble import Bubble
from app.models.ocr_result import OCRResult
from app.pipeline.pipeline_context import PipelineContext, sha256_json
from app.pipeline.stages.base import is_stage_cache_hit, record_stage_run
from app.providers.base import DetectionProvider

logger = get_logger("pipeline.stages.detection")


def run_detection_stage(
    db: Session,
    ctx: PipelineContext,
    settings: Settings,
    provider: DetectionProvider,
) -> None:
    started_at = utc_now()
    prep_hash = ctx.stage_hashes.get("preprocessing", ctx.page_checksum)
    input_hash = sha256_json(
        {
            "prep_hash": prep_hash,
            "provider": provider.name,
            "provider_version": provider.version,
            "model_filename": getattr(provider, "model_filename", "default"),
            "conf_threshold": settings.DETECTION_CONFIDENCE_THRESHOLD,
            "input_size": settings.DETECTION_INPUT_SIZE,
            "reading_direction": ctx.reading_direction,
            "default_lang": ctx.source_language,
        }
    )
    ctx.stage_hashes["detection"] = input_hash

    existing_bubbles = list(
        db.scalars(
            select(Bubble)
            .options(selectinload(Bubble.ocr_results))
            .where(Bubble.page_id == ctx.page_id)
        ).all()
    )

    cached = (
        None
        if ctx.force
        else is_stage_cache_hit(
            db,
            page_id=ctx.page_id,
            stage_name="detection",
            input_hash=input_hash,
            provider=provider.name,
            provider_version=provider.version,
        )
    )

    if cached and existing_bubbles:
        ctx.stage_statuses["detection"] = "cached"
        record_stage_run(
            db=db,
            job_id=ctx.job_id,
            page_id=ctx.page_id,
            stage_name="detection",
            status="cached",
            input_hash=input_hash,
            provider=provider.name,
            provider_version=provider.version,
            output_ref=cached.output_ref,
            started_at=started_at,
        )
        logger.info(f"[CACHE HIT] Page {ctx.page_id}: detection skipped ({len(existing_bubbles)} bubbles)")
        return

    if ctx.image is None:
        raise RuntimeError("Preprocessing must load ctx.image before detection stage.")

    raw_tile_items: List[TileDetectionItem] = []
    for tile in ctx.tiles:
        tile_img = crop_tile_image(ctx.image, tile)
        try:
            regions = provider.detect(tile_img)
        finally:
            if tile_img is not ctx.image:
                tile_img.close()

        for reg in regions:
            clipped = is_box_clipped_at_internal_boundary(
                reg.bbox, tile, full_height=ctx.height, margin=6.0
            )
            orig_bbox = map_tile_bbox_to_original(reg.bbox, tile)
            raw_tile_items.append(
                TileDetectionItem(
                    bbox=orig_bbox,
                    region_type=reg.region_type,
                    score=reg.score,
                    tile_index=tile.index,
                    clipped=clipped,
                    metadata=reg.metadata,
                )
            )

    merged_items = merge_tile_detections(raw_tile_items)
    detections_payload = [
        {
            "bbox": list(m.bbox),
            "region_type": m.region_type,
            "score": m.score,
        }
        for m in merged_items
    ]
    logical_bubbles = group_detector_regions(
        detections_payload,
        reading_direction=ctx.reading_direction,
        default_lang="ja" if ctx.source_language == "auto" else ctx.source_language,
    )
    ctx.logical_bubbles = logical_bubbles

    # Preserve manual bubbles and any manual OCR edits on overlapping old auto bubbles
    preserved_manual_ocr: List[Tuple[Tuple[float, float, float, float], OCRResult, bool, int]] = []
    for old_b in existing_bubbles:
        if old_b.is_manual:
            continue
        cur_ocr = next((o for o in reversed(old_b.ocr_results) if o.is_current), None)
        if ctx.preserve_manual and cur_ocr and cur_ocr.is_manual_edit and cur_ocr.status == "valid":
            old_bbox = tuple(float(v) for v in old_b.geometry["bbox"])
            preserved_manual_ocr.append((old_bbox, cur_ocr, old_b.order_locked, old_b.reading_order))
        db.delete(old_b)
    db.flush()

    used_preserved = set()
    created_count = 0
    for idx, lb in enumerate(logical_bubbles, start=1):
        geom = {
            "bbox": [round(v, 2) for v in lb.bbox],
            "bubble_bbox": [round(v, 2) for v in lb.bubble_bbox] if lb.bubble_bbox else None,
            "text_regions": [[round(v, 2) for v in r] for r in lb.text_regions],
            "orientation_hint": lb.orientation_hint,
            "source_class": lb.source_class,
        }
        status = lb.status
        if lb.confidence < settings.LOW_CONFIDENCE_THRESHOLD:
            status = "needs_review"

        matched_ocr: Optional[OCRResult] = None
        matched_locked = False
        matched_order = idx
        best_iou = 0.0
        for p_idx, (old_bbox, ocr_obj, old_locked, old_order) in enumerate(preserved_manual_ocr):
            if p_idx in used_preserved:
                continue
            iou = compute_iou(lb.bbox, old_bbox)
            if iou >= 0.50 and iou > best_iou:
                best_iou = iou
                matched_ocr = ocr_obj
                matched_locked = old_locked
                matched_order = old_order
                used_preserved.add(p_idx)

        new_bubble = Bubble(
            page_id=ctx.page_id,
            bubble_type=lb.bubble_type,
            geometry=geom,
            reading_order=matched_order,
            confidence=lb.confidence,
            status="reviewed" if matched_ocr else status,
            is_manual=False,
            order_locked=matched_locked,
        )
        db.add(new_bubble)
        db.flush()

        if matched_ocr is not None:
            copied_ocr = OCRResult(
                bubble_id=new_bubble.id,
                provider=matched_ocr.provider,
                provider_version=matched_ocr.provider_version,
                source_text=matched_ocr.source_text,
                detected_language=matched_ocr.detected_language,
                confidence=matched_ocr.confidence,
                orientation=matched_ocr.orientation,
                is_manual_edit=True,
                is_current=True,
                status="valid",
            )
            db.add(copied_ocr)

        created_count += 1

    output_ref = json.dumps(
        {
            "raw_detections": len(raw_tile_items),
            "merged_detections": len(merged_items),
            "logical_bubbles": created_count,
        }
    )
    ctx.stage_statuses["detection"] = "completed"
    record_stage_run(
        db=db,
        job_id=ctx.job_id,
        page_id=ctx.page_id,
        stage_name="detection",
        status="completed",
        input_hash=input_hash,
        provider=provider.name,
        provider_version=provider.version,
        output_ref=output_ref,
        started_at=started_at,
    )
    logger.info(
        f"[STAGE] Page {ctx.page_id}: detection complete "
        f"(raw={len(raw_tile_items)}, merged={len(merged_items)}, logical={created_count})"
    )

