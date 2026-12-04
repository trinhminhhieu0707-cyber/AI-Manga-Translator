"""Reading order stage: optional non-AI XY-cut panel split + geometric bubble ordering."""

from __future__ import annotations

import json
from PIL import Image
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.config import Settings
from app.core.logging import get_logger
from app.engines.panel_split import assign_bubbles_to_panels, split_panels_xy_cut
from app.engines.reading_order import ReadingOrderNode, compute_reading_order
from app.engines.review_flags import is_ocr_text_suspect
from app.models.base import utc_now
from app.models.bubble import Bubble
from app.pipeline.pipeline_context import PipelineContext, sha256_json
from app.pipeline.stages.base import is_stage_cache_hit, record_stage_run

logger = get_logger("pipeline.stages.reading_order")
PROVIDER_NAME = "xy_cut_geometric_reading_order"
PROVIDER_VERSION = "1.5"


def run_reading_order_stage(db: Session, ctx: PipelineContext, settings: Settings) -> None:
    started_at = utc_now()
    bubbles = list(
        db.scalars(
            select(Bubble)
            .options(selectinload(Bubble.ocr_results))
            .where(Bubble.page_id == ctx.page_id)
            .order_by(Bubble.reading_order.asc(), Bubble.created_at.asc())
        ).all()
    )

    def _current_ocr(b: Bubble):
        cur = next((o for o in reversed(b.ocr_results) if o.is_current), None)
        return cur if cur is not None else (b.ocr_results[-1] if b.ocr_results else None)

    sig = [
        {
            "id": b.id,
            "bubble_type": b.bubble_type,
            "bbox": b.geometry.get("bbox"),
            "order_locked": b.order_locked,
            "existing_order": b.reading_order if b.order_locked else None,
            "ocr_conf": round(cur.confidence, 4) if (cur := _current_ocr(b)) else None,
            "ocr_text": cur.source_text if cur else None,
        }
        for b in bubbles
    ]
    input_hash = sha256_json(
        {
            "bubbles": sig,
            "reading_direction": ctx.reading_direction,
            "width": ctx.width,
            "height": ctx.height,
            "xy_cut_enabled": settings.ENABLE_XY_CUT_PANEL_SPLIT,
            "panel_min_size": settings.PANEL_MIN_SIZE_PX,
            "panel_gutter_min_width": settings.PANEL_GUTTER_MIN_WIDTH_PX,
            "panel_gutter_min_width_ratio": settings.PANEL_GUTTER_MIN_WIDTH_RATIO,
            "panel_gutter_min_px_floor": settings.PANEL_GUTTER_MIN_PX_FLOOR,
            "panel_white_threshold": settings.PANEL_WHITE_THRESHOLD,
            "panel_black_threshold": settings.PANEL_BLACK_THRESHOLD,
            "panel_gutter_max_std": settings.PANEL_GUTTER_MAX_STD,
            "panel_gutter_ratio": settings.PANEL_GUTTER_RATIO,
            "enable_relaxed_panel_split": settings.ENABLE_RELAXED_PANEL_SPLIT,
            "panel_relaxed_gutter_ratio": settings.PANEL_RELAXED_GUTTER_RATIO,
            "panel_relaxed_min_contiguous_ratio": settings.PANEL_RELAXED_MIN_CONTIGUOUS_RATIO,
            "low_ocr_confidence_threshold": settings.LOW_OCR_CONFIDENCE_THRESHOLD,
        }
    )
    ctx.stage_hashes["reading_order"] = input_hash

    cached = (
        None
        if ctx.force
        else is_stage_cache_hit(
            db,
            page_id=ctx.page_id,
            stage_name="reading_order",
            input_hash=input_hash,
            provider=PROVIDER_NAME,
            provider_version=PROVIDER_VERSION,
        )
    )

    if cached:
        ctx.stage_statuses["reading_order"] = "cached"
        if cached.output_ref:
            try:
                ref = json.loads(cached.output_ref)
                ctx.panel_split_fallback = bool(ref.get("panel_split_fallback", False))
                ctx.panel_split_reason = ref.get("panel_split_reason")
                ctx.panel_split_confidence = ref.get("panel_split_confidence", "fallback")
            except Exception:
                pass
        record_stage_run(
            db=db,
            job_id=ctx.job_id,
            page_id=ctx.page_id,
            stage_name="reading_order",
            status="cached",
            input_hash=input_hash,
            provider=PROVIDER_NAME,
            provider_version=PROVIDER_VERSION,
            output_ref=cached.output_ref,
            started_at=started_at,
        )
        logger.info(f"[CACHE HIT] Page {ctx.page_id}: reading_order skipped")
        return

    # Load image lazily only if XY-cut panel split is enabled and image not open
    opened_locally = False
    work_img = ctx.image
    if settings.ENABLE_XY_CUT_PANEL_SPLIT and work_img is None and ctx.image_path.exists():
        work_img = Image.open(ctx.image_path).convert("RGB")
        opened_locally = True

    ignore_bboxes = [
        tuple(float(v) for v in b.geometry["bbox"])  # type: ignore[misc]
        for b in bubbles
        if b.geometry and "bbox" in b.geometry
    ]

    try:
        if work_img is not None:
            split_res = split_panels_xy_cut(
                work_img,
                reading_direction=ctx.reading_direction,
                enabled=settings.ENABLE_XY_CUT_PANEL_SPLIT,
                ignore_bboxes=ignore_bboxes,
                min_panel_size=settings.PANEL_MIN_SIZE_PX,
                min_gutter_width=settings.PANEL_GUTTER_MIN_WIDTH_PX,
                min_gutter_width_ratio=settings.PANEL_GUTTER_MIN_WIDTH_RATIO,
                min_gutter_floor_px=settings.PANEL_GUTTER_MIN_PX_FLOOR,
                white_threshold=settings.PANEL_WHITE_THRESHOLD,
                black_threshold=settings.PANEL_BLACK_THRESHOLD,
                gutter_std_threshold=settings.PANEL_GUTTER_MAX_STD,
                gutter_ratio=settings.PANEL_GUTTER_RATIO,
                allow_relaxed=settings.ENABLE_RELAXED_PANEL_SPLIT,
                relaxed_gutter_ratio=settings.PANEL_RELAXED_GUTTER_RATIO,
                relaxed_min_contiguous_ratio=settings.PANEL_RELAXED_MIN_CONTIGUOUS_RATIO,
            )
        else:
            split_res = split_panels_xy_cut(
                Image.new("RGB", (max(1, ctx.width), max(1, ctx.height)), (255, 255, 255)),
                reading_direction=ctx.reading_direction,
                enabled=False,
            )
    finally:
        if opened_locally and work_img is not None:
            work_img.close()

    ctx.panels = list(split_res.panels)
    ctx.panel_split_fallback = split_res.used_fallback
    ctx.panel_split_reason = split_res.fallback_reason
    ctx.panel_split_confidence = split_res.confidence

    panel_order_map = None
    if not split_res.used_fallback and split_res.panels:
        bubble_boxes = [tuple(float(v) for v in b.geometry["bbox"]) for b in bubbles]  # type: ignore[misc]
        assigned_panels = assign_bubbles_to_panels(bubble_boxes, split_res.panels)
        for b, panel in zip(bubbles, assigned_panels):
            geom = dict(b.geometry or {})
            if panel is not None:
                b.panel_id = panel.panel_id
                geom["panel_bbox"] = list(panel.bbox)
                geom["panel_order"] = panel.order
                geom["panel_split_confidence"] = split_res.confidence
            else:
                b.panel_id = None
                geom.pop("panel_bbox", None)
                geom.pop("panel_order", None)
                geom.pop("panel_split_confidence", None)
            b.geometry = geom
        # Only trust XY-cut tree ordering directly when split confidence is strict
        if split_res.confidence == "strict":
            panel_order_map = {p.panel_id: p.order for p in split_res.panels}
        else:
            ctx.warnings.append("panel_split_confidence:relaxed")
            # Clear uncertain panel_id grouping for ordering so relaxed noise won't distort speech order
            for b in bubbles:
                b.panel_id = None
    else:
        # Fail-safe fallback: clear panel assignments and rely on page geometric heuristic
        for b in bubbles:
            b.panel_id = None
            if b.geometry and ("panel_bbox" in b.geometry or "panel_order" in b.geometry or "panel_split_confidence" in b.geometry):
                geom = dict(b.geometry)
                geom.pop("panel_bbox", None)
                geom.pop("panel_order", None)
                geom.pop("panel_split_confidence", None)
                b.geometry = geom
        if split_res.fallback_reason:
            ctx.warnings.append(f"panel_split_fallback:{split_res.fallback_reason}")

    nodes = []
    panel_bbox_map = (
        {p.panel_id: p.bbox for p in split_res.panels}
        if (not split_res.used_fallback and split_res.confidence == "strict")
        else {}
    )
    for b in bubbles:
        cur_ocr = _current_ocr(b)
        crop_boxes = (b.geometry or {}).get("text_regions") or [b.geometry["bbox"]]
        suspect = (
            bool(cur_ocr and not cur_ocr.is_manual_edit and is_ocr_text_suspect(cur_ocr.source_text, crop_boxes=crop_boxes))
            or ("ocr_suspect" in ((b.geometry or {}).get("review_reasons") or []))
        )
        nodes.append(
            ReadingOrderNode(
                item_id=b.id,
                bbox=tuple(float(v) for v in b.geometry["bbox"]),  # type: ignore[arg-type]
                panel_id=b.panel_id,
                existing_order=b.reading_order,
                order_locked=b.order_locked,
                bubble_type=b.bubble_type,
                ocr_confidence=cur_ocr.confidence if cur_ocr else None,
                ocr_text=cur_ocr.source_text if cur_ocr else None,
                ocr_suspect=suspect,
                panel_bbox=panel_bbox_map.get(b.panel_id) if b.panel_id else None,
            )
        )
    order_map = compute_reading_order(
        nodes,
        reading_direction=ctx.reading_direction,
        page_width=ctx.width,
        page_height=ctx.height,
        preserve_locked=ctx.preserve_manual,
        panel_order=panel_order_map,
        low_ocr_confidence_threshold=settings.LOW_OCR_CONFIDENCE_THRESHOLD,
    )

    for b in bubbles:
        new_order = order_map.get(b.id)
        if new_order is not None and b.reading_order != new_order:
            b.reading_order = new_order
            b.updated_at = utc_now()

    output_ref = json.dumps(
        {
            "count": len(order_map),
            "direction": ctx.reading_direction,
            "panel_split_used": not split_res.used_fallback,
            "panel_count": len(split_res.panels),
            "panel_split_fallback": split_res.used_fallback,
            "panel_split_reason": split_res.fallback_reason,
            "panel_split_confidence": split_res.confidence,
            "panels": [
                {"panel_id": p.panel_id, "order": p.order, "bbox": list(p.bbox)}
                for p in split_res.panels
            ],
        },
        ensure_ascii=False,
    )
    ctx.stage_statuses["reading_order"] = "completed"
    record_stage_run(
        db=db,
        job_id=ctx.job_id,
        page_id=ctx.page_id,
        stage_name="reading_order",
        status="completed",
        input_hash=input_hash,
        provider=PROVIDER_NAME,
        provider_version=PROVIDER_VERSION,
        output_ref=output_ref,
        started_at=started_at,
    )
    logger.info(
        f"[STAGE] Page {ctx.page_id}: reading_order complete "
        f"(bubbles={len(order_map)}, panels={len(split_res.panels)}, fallback={split_res.used_fallback})"
    )
