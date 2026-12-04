"""Preprocessing stage: load original image lazily, apply EXIF orientation, compute tile windows."""

from __future__ import annotations

import json
from PIL import Image, ImageOps
from sqlalchemy.orm import Session

from app.config import Settings
from app.core.logging import get_logger
from app.engines.review_flags import check_low_resolution_warning
from app.engines.tiling import compute_tile_windows
from app.models.base import utc_now
from app.pipeline.pipeline_context import PipelineContext, sha256_json
from app.pipeline.stages.base import is_stage_cache_hit, record_stage_run

logger = get_logger("pipeline.stages.preprocessing")


def run_preprocessing_stage(db: Session, ctx: PipelineContext, settings: Settings) -> None:
    started_at = utc_now()
    input_hash = sha256_json(
        {
            "page_checksum": ctx.page_checksum,
            "width": ctx.width,
            "height": ctx.height,
            "trigger_height": settings.TILE_TRIGGER_HEIGHT,
            "tile_height": settings.TILE_HEIGHT,
            "tile_overlap": settings.TILE_OVERLAP,
        }
    )
    ctx.stage_hashes["preprocessing"] = input_hash

    if not ctx.image_path.exists():
        raise FileNotFoundError(f"Original page image missing on disk: {ctx.image_path}")

    with Image.open(ctx.image_path) as raw_img:
        transposed = ImageOps.exif_transpose(raw_img)
        rgb_img = transposed.convert("RGB")
        ctx.image = rgb_img
        ctx.width, ctx.height = rgb_img.size

    ctx.tiles = compute_tile_windows(
        width=ctx.width,
        height=ctx.height,
        trigger_height=settings.TILE_TRIGGER_HEIGHT,
        tile_height=settings.TILE_HEIGHT,
        overlap=settings.TILE_OVERLAP,
    )

    cached = (
        None
        if ctx.force
        else is_stage_cache_hit(
            db,
            page_id=ctx.page_id,
            stage_name="preprocessing",
            input_hash=input_hash,
            provider="pillow_tiling",
            provider_version="1.0",
        )
    )

    low_res_warning = check_low_resolution_warning(
        ctx.width, ctx.height, settings.LOW_RESOLUTION_LONG_EDGE_THRESHOLD
    )
    if low_res_warning and low_res_warning not in ctx.warnings:
        ctx.warnings.append(low_res_warning)

    output_ref = json.dumps(
        {
            "tile_count": len(ctx.tiles),
            "width": ctx.width,
            "height": ctx.height,
            "low_resolution": low_res_warning is not None,
            "low_resolution_warning": low_res_warning,
        },
        ensure_ascii=False,
    )
    status = "cached" if cached else "completed"
    ctx.stage_statuses["preprocessing"] = status

    record_stage_run(
        db=db,
        job_id=ctx.job_id,
        page_id=ctx.page_id,
        stage_name="preprocessing",
        status=status,
        input_hash=input_hash,
        provider="pillow_tiling",
        provider_version="1.0",
        output_ref=output_ref,
        started_at=started_at,
    )
    if cached:
        logger.info(f"[CACHE HIT] Page {ctx.page_id}: preprocessing skipped (tiles={len(ctx.tiles)})")
    else:
        logger.info(f"[STAGE] Page {ctx.page_id}: preprocessing complete ({ctx.width}x{ctx.height}, tiles={len(ctx.tiles)})")

