"""Reading order stage: sort page bubbles geometrically while preserving locked manual orders."""

from __future__ import annotations

import json
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.core.logging import get_logger
from app.engines.reading_order import ReadingOrderNode, compute_reading_order
from app.models.base import utc_now
from app.models.bubble import Bubble
from app.pipeline.pipeline_context import PipelineContext, sha256_json
from app.pipeline.stages.base import is_stage_cache_hit, record_stage_run

logger = get_logger("pipeline.stages.reading_order")


def run_reading_order_stage(db: Session, ctx: PipelineContext, settings: Settings) -> None:
    started_at = utc_now()
    bubbles = list(
        db.scalars(
            select(Bubble)
            .where(Bubble.page_id == ctx.page_id)
            .order_by(Bubble.reading_order.asc(), Bubble.created_at.asc())
        ).all()
    )

    sig = [
        {
            "id": b.id,
            "bbox": b.geometry.get("bbox"),
            "panel_id": b.panel_id,
            "order_locked": b.order_locked,
            "existing_order": b.reading_order if b.order_locked else None,
        }
        for b in bubbles
    ]
    input_hash = sha256_json(
        {
            "bubbles": sig,
            "reading_direction": ctx.reading_direction,
            "width": ctx.width,
            "height": ctx.height,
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
            provider="geometric_reading_order",
            provider_version="1.0",
        )
    )

    if cached:
        ctx.stage_statuses["reading_order"] = "cached"
        record_stage_run(
            db=db,
            job_id=ctx.job_id,
            page_id=ctx.page_id,
            stage_name="reading_order",
            status="cached",
            input_hash=input_hash,
            provider="geometric_reading_order",
            provider_version="1.0",
            output_ref=cached.output_ref,
            started_at=started_at,
        )
        logger.info(f"[CACHE HIT] Page {ctx.page_id}: reading_order skipped")
        return

    nodes = [
        ReadingOrderNode(
            item_id=b.id,
            bbox=tuple(float(v) for v in b.geometry["bbox"]),  # type: ignore[arg-type]
            panel_id=b.panel_id,
            existing_order=b.reading_order,
            order_locked=b.order_locked,
        )
        for b in bubbles
    ]
    order_map = compute_reading_order(
        nodes,
        reading_direction=ctx.reading_direction,
        page_width=ctx.width,
        page_height=ctx.height,
        preserve_locked=ctx.preserve_manual,
    )

    for b in bubbles:
        new_order = order_map.get(b.id)
        if new_order is not None and b.reading_order != new_order:
            b.reading_order = new_order
            b.updated_at = utc_now()

    output_ref = json.dumps({"count": len(order_map), "direction": ctx.reading_direction})
    ctx.stage_statuses["reading_order"] = "completed"
    record_stage_run(
        db=db,
        job_id=ctx.job_id,
        page_id=ctx.page_id,
        stage_name="reading_order",
        status="completed",
        input_hash=input_hash,
        provider="geometric_reading_order",
        provider_version="1.0",
        output_ref=output_ref,
        started_at=started_at,
    )
    logger.info(f"[STAGE] Page {ctx.page_id}: reading_order complete ({len(order_map)} bubbles)")

