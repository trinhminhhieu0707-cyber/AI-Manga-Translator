"""Detection stage: run DetectionProvider per tile, stitch overlaps, group bubbles, and persist."""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional, Tuple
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
from app.services.bubble_service import invalidate_downstream_runs, sync_bubble_review_state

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

    if not ctx.preserve_manual:
        for old_b in existing_bubbles:
            db.delete(old_b)
        db.flush()

        created_count = 0
        for idx, lb in enumerate(logical_bubbles, start=1):
            geom = {
                "bbox": [round(v, 2) for v in lb.bbox],
                "bubble_bbox": [round(v, 2) for v in lb.bubble_bbox] if lb.bubble_bbox else None,
                "text_regions": [[round(v, 2) for v in r] for r in lb.text_regions],
                "orientation_hint": lb.orientation_hint,
                "source_class": lb.source_class,
            }
            new_bubble = Bubble(
                page_id=ctx.page_id,
                bubble_type=lb.bubble_type,
                geometry=geom,
                reading_order=idx,
                confidence=lb.confidence,
                status=lb.status,
                is_manual=False,
                order_locked=False,
                is_ignored=False,
            )
            sync_bubble_review_state(new_bubble, settings, use_ocr=False)
            db.add(new_bubble)
            created_count += 1
    else:
        # Preserve manual bubbles and match overlapping auto bubbles in-place (IoU >= 0.50)
        # so bubble IDs, OCR history, and future translation references stay intact.
        kept_manual_boxes: List[Tuple[float, float, float, float]] = []
        auto_existing: List[Bubble] = []
        for old_b in existing_bubbles:
            if old_b.is_manual:
                kept_manual_boxes.append(tuple(float(v) for v in old_b.geometry["bbox"]))  # type: ignore[arg-type]
            else:
                auto_existing.append(old_b)

        unclaimed_logical: List[Tuple[int, Any]] = []
        for idx, lb in enumerate(logical_bubbles, start=1):
            if any(compute_iou(lb.bbox, mb) >= 0.50 for mb in kept_manual_boxes):
                continue
            unclaimed_logical.append((idx, lb))

        # Optimal 1-to-1 greedy match ordered by highest IoU first
        candidate_pairs: List[Tuple[float, int, int]] = []
        for u_pos, (_idx, lb) in enumerate(unclaimed_logical):
            for o_pos, old_b in enumerate(auto_existing):
                old_bbox = tuple(float(v) for v in old_b.geometry["bbox"])
                iou = compute_iou(lb.bbox, old_bbox)
                if iou >= 0.50:
                    candidate_pairs.append((iou, u_pos, o_pos))
        candidate_pairs.sort(key=lambda item: (-item[0], item[1], item[2]))

        matched_old_by_u: Dict[int, Bubble] = {}
        used_u: set[int] = set()
        used_o: set[int] = set()
        for _iou, u_pos, o_pos in candidate_pairs:
            if u_pos in used_u or o_pos in used_o:
                continue
            used_u.add(u_pos)
            used_o.add(o_pos)
            matched_old_by_u[u_pos] = auto_existing[o_pos]

        now = utc_now()
        # Only delete unmatched auto bubbles that have NO manual edits, order locks, or ignore flags
        for o_pos, old_b in enumerate(auto_existing):
            if o_pos in used_o:
                continue
            cur_ocr = next((o for o in reversed(old_b.ocr_results or []) if o.is_current), None)
            has_manual_ocr = bool(cur_ocr and cur_ocr.is_manual_edit and cur_ocr.status == "valid")
            is_ign = bool(getattr(old_b, "is_ignored", False))
            if has_manual_ocr or old_b.order_locked or is_ign:
                continue
            db.delete(old_b)
        db.flush()

        created_count = 0
        for u_pos, (idx, lb) in enumerate(unclaimed_logical):
            geom = {
                "bbox": [round(v, 2) for v in lb.bbox],
                "bubble_bbox": [round(v, 2) for v in lb.bubble_bbox] if lb.bubble_bbox else None,
                "text_regions": [[round(v, 2) for v in r] for r in lb.text_regions],
                "orientation_hint": lb.orientation_hint,
                "source_class": lb.source_class,
            }
            matched_old = matched_old_by_u.get(u_pos)
            if matched_old is not None:
                cur_ocr = next((o for o in reversed(matched_old.ocr_results or []) if o.is_current), None)
                has_manual_ocr = bool(cur_ocr and cur_ocr.is_manual_edit and cur_ocr.status == "valid")
                old_geom = matched_old.geometry or {}
                geom_changed = (
                    old_geom.get("bbox") != geom["bbox"]
                    or old_geom.get("text_regions") != geom["text_regions"]
                )
                if cur_ocr and not has_manual_ocr and cur_ocr.status == "valid" and geom_changed:
                    cur_ocr.status = "invalidated"

                matched_old.bubble_type = lb.bubble_type
                merged_geom = dict(old_geom)
                merged_geom.update(geom)
                matched_old.geometry = merged_geom
                matched_old.confidence = lb.confidence
                if not matched_old.order_locked:
                    matched_old.reading_order = idx
                if has_manual_ocr:
                    matched_old.status = "reviewed"
                    sync_bubble_review_state(matched_old, settings, ocr_result=cur_ocr)
                elif ctx.force or geom_changed or cur_ocr is None or cur_ocr.status != "valid":
                    sync_bubble_review_state(matched_old, settings, use_ocr=False, force_unreviewed=True)
                else:
                    sync_bubble_review_state(matched_old, settings, ocr_result=cur_ocr)
                matched_old.updated_at = now
                created_count += 1
            else:
                new_bubble = Bubble(
                    page_id=ctx.page_id,
                    bubble_type=lb.bubble_type,
                    geometry=geom,
                    reading_order=idx,
                    confidence=lb.confidence,
                    status=lb.status,
                    is_manual=False,
                    order_locked=False,
                    is_ignored=False,
                )
                sync_bubble_review_state(new_bubble, settings, use_ocr=False)
                db.add(new_bubble)
                created_count += 1

    invalidate_downstream_runs(db, ctx.page_id, ["inpainting", "translation", "typesetting"])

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

