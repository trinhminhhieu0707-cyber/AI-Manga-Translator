"""Inpainting pipeline stage: generate masks, classify backgrounds, inpaint crops, save PNG assets."""

from __future__ import annotations

import gc
import hashlib
import io
import json
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence
import numpy as np
from PIL import Image
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import Settings
from app.core.exceptions import ConflictError, FileValidationError, NotFoundError
from app.core.logging import get_logger
from app.engines.inpainting import (
    CLASSIFIER_VERSION,
    MASK_ALGO_VERSION,
    clamp_box_to_image,
    run_bubble_inpaint_on_crop,
)
from app.models.asset import Asset
from app.models.base import utc_now
from app.models.bubble import Bubble
from app.models.page import Page
from app.pipeline.pipeline_context import sha256_json
from app.pipeline.stages.base import is_stage_cache_hit, record_stage_run
from app.providers.base import InpaintProvider
from app.services.bubble_service import invalidate_downstream_runs
from app.services.inpaint_service import prune_old_inpaint_assets
from app.storage.file_store import FileStore
from app.storage.paths import get_page_dir

logger = get_logger("pipeline.stages.inpainting")


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(64 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def run_inpainting_stage(
    db: Session,
    *,
    page: Page,
    job_id: Optional[str],
    settings: Settings,
    provider: InpaintProvider,
    file_store: FileStore,
    bubble_ids: Optional[Sequence[str]] = None,
    include_types: Sequence[str] = ("speech", "narration"),
    dilate_px: Optional[int] = None,
    method: str = "auto",
    force: bool = False,
    allow_high_risk: bool = False,
    check_cancelled: Optional[Callable[[], bool]] = None,
    progress_callback: Optional[Callable[[str, int], None]] = None,
) -> Dict[str, Any]:
    """
    Run mask generation + region classification + risk guards + inpainting on a single page.

    Strictly operates on per-bubble crops from original.jpg, supports incremental merging
    over active assets when targeted `bubble_ids` are passed, records skipped high-risk bubbles
    without silent omissions, caches via comprehensive input_hash, and prunes historical versions.
    """
    started_at = utc_now()
    t_stage_start = time.perf_counter()

    req_method = (method or settings.INPAINT_DEFAULT_METHOD).lower()
    if req_method == "lama" or provider.status != "IMPLEMENTED":
        raise ConflictError(
            f"Inpainting method '{req_method}' / provider '{provider.name}' is NOT_IMPLEMENTED in M3a."
        )
    health = provider.healthcheck()
    if not health.healthy or not health.model_downloaded:
        raise ConflictError(
            f"Inpainting provider '{provider.name}' is not ready: {health.message}"
        )

    orig_path = file_store.from_relative_path(page.original_path)
    if not orig_path.exists():
        raise NotFoundError("Image file on disk", page.original_path)

    all_bubbles = list(
        db.scalars(
            select(Bubble)
            .where(Bubble.page_id == page.id)
            .order_by(Bubble.reading_order.asc(), Bubble.created_at.asc())
        ).all()
    )
    if not all_bubbles:
        raise FileValidationError(
            f"Page '{page.id}' has no detected bubbles. Run detection before inpainting."
        )

    bubble_by_id = {b.id: b for b in all_bubbles}
    eff_include_types = sorted(set(include_types or ("speech", "narration")))
    eff_dilate = settings.INPAINT_DEFAULT_DILATE_PX if dilate_px is None else max(0, int(dilate_px))

    target_bubbles: List[Bubble] = []
    ignored_skipped_ids: List[str] = []
    excluded_type_skipped_ids: List[str] = []

    if bubble_ids is not None:
        unique_ids = list(dict.fromkeys(bubble_ids))
        missing = [bid for bid in unique_ids if bid not in bubble_by_id]
        if missing:
            raise FileValidationError(
                f"Invalid bubble IDs for page '{page.id}': {', '.join(missing[:5])}"
            )
        ignored_targeted = [bid for bid in unique_ids if getattr(bubble_by_id[bid], "is_ignored", False)]
        if ignored_targeted:
            raise FileValidationError(
                f"Ignored bubbles cannot be inpainted directly: {', '.join(ignored_targeted[:5])}"
            )
        target_bubbles = [bubble_by_id[bid] for bid in unique_ids]
    else:
        for b in all_bubbles:
            if getattr(b, "is_ignored", False):
                ignored_skipped_ids.append(b.id)
                continue
            if b.bubble_type not in eff_include_types:
                excluded_type_skipped_ids.append(b.id)
                continue
            target_bubbles.append(b)

    active_asset = db.scalar(
        select(Asset)
        .where(
            Asset.page_id == page.id,
            Asset.asset_type == "inpainted",
            Asset.status == "active",
        )
        .order_by(Asset.version.desc())
        .limit(1)
    )
    active_mask_asset = (
        db.scalar(
            select(Asset)
            .where(
                Asset.page_id == page.id,
                Asset.asset_type == "mask",
                Asset.status == "active",
                Asset.version == active_asset.version,
            )
            .limit(1)
        )
        if active_asset is not None
        else None
    )

    merging_incremental = (
        bubble_ids is not None
        and active_asset is not None
        and file_store.from_relative_path(active_asset.file_path).exists()
    )

    bubble_sig = sorted(
        [
            {
                "id": b.id,
                "bubble_type": b.bubble_type,
                "is_ignored": bool(getattr(b, "is_ignored", False)),
                "bbox": (b.geometry or {}).get("bbox"),
                "bubble_bbox": (b.geometry or {}).get("bubble_bbox"),
                "text_regions": (b.geometry or {}).get("text_regions"),
                "source_class": (b.geometry or {}).get("source_class"),
                "manual_no_bubble": bool((b.geometry or {}).get("manual_no_bubble")),
            }
            for b in target_bubbles
        ],
        key=lambda item: item["id"],
    )
    input_hash = sha256_json(
        {
            "page_checksum": page.checksum,
            "mask_algo_version": MASK_ALGO_VERSION,
            "classifier_version": CLASSIFIER_VERSION,
            "provider": provider.name,
            "provider_version": provider.version,
            "method": req_method,
            "dilate_px": eff_dilate,
            "allow_high_risk": bool(allow_high_risk),
            "include_types": eff_include_types,
            "explicit_bubble_ids": sorted(bubble_ids) if bubble_ids is not None else None,
            "base_asset_checksum": active_asset.checksum if merging_incremental and active_asset else None,
            "bubbles": bubble_sig,
            "ignored_skipped_ids": sorted(ignored_skipped_ids),
            "excluded_type_skipped_ids": sorted(excluded_type_skipped_ids),
            "thresholds": {
                "border_inset": settings.INPAINT_BUBBLE_BORDER_INSET_PX,
                "bubble_interior_inset": settings.INPAINT_BUBBLE_INTERIOR_INSET_PX,
                "no_bubble_max_dilate": settings.INPAINT_NO_BUBBLE_MAX_DILATE_PX,
                "feather": settings.INPAINT_FEATHER_PX,
                "context_px": settings.INPAINT_CROP_CONTEXT_PX,
                "ring_outer_px": settings.INPAINT_RING_OUTER_PX,
                "white_min_luma": settings.INPAINT_UNIFORM_WHITE_MIN_LUMA,
                "uniform_max_std": settings.INPAINT_UNIFORM_MAX_STD,
                "uniform_max_mad": settings.INPAINT_UNIFORM_MAX_MAD,
                "uniform_min_dom": settings.INPAINT_UNIFORM_MIN_DOMINANT_RATIO,
                "uniform_dom_tol": settings.INPAINT_UNIFORM_DOMINANT_TOL,
                "simple_max_std": settings.INPAINT_SIMPLE_MAX_STD,
                "simple_min_dom": settings.INPAINT_SIMPLE_MIN_DOMINANT_RATIO,
                "complex_min_edge": settings.INPAINT_COMPLEX_MIN_EDGE_DENSITY,
                "ellipse_corner_tol": settings.INPAINT_ELLIPSE_CORNER_TOL,
                "ellipse_corner_min_mismatch": settings.INPAINT_ELLIPSE_CORNER_MIN_MISMATCH,
                "border_wall_delta": settings.INPAINT_BORDER_WALL_DELTA,
                "border_wall_pre_min_dom": settings.INPAINT_BORDER_WALL_PRE_MIN_DOM,
                "border_wall_max_fraction": settings.INPAINT_BORDER_WALL_MAX_FRACTION,
                "max_ring_trim_fraction": settings.INPAINT_MAX_RING_TRIM_FRACTION,
                "ring_edge_lap_thresh": settings.INPAINT_RING_EDGE_LAPLACIAN_THRESH,
                "min_comp_area": settings.INPAINT_MASK_MIN_COMPONENT_AREA,
                "solid_fallback_ratio": settings.INPAINT_SOLID_FALLBACK_INSET_RATIO,
                "max_mask_ratio_no_bubble": settings.INPAINT_MAX_MASK_BBOX_RATIO_NO_BUBBLE,
                "max_mask_ratio_bubble": settings.INPAINT_MAX_MASK_BBOX_RATIO_BUBBLE,
                "post_border_loss_max": settings.INPAINT_POST_BORDER_LOSS_MAX_RATIO,
                "skip_high_risk_auto": settings.INPAINT_SKIP_HIGH_RISK_IN_AUTO,
                "enclosed_search_min_pad": settings.INPAINT_ENCLOSED_SEARCH_MIN_PAD_PX,
                "enclosed_search_max_pad": settings.INPAINT_ENCLOSED_SEARCH_MAX_PAD_PX,
                "enclosed_min_bbox_cov": settings.INPAINT_ENCLOSED_MIN_BBOX_COVERAGE,
            },
        }
    )

    if progress_callback:
        progress_callback("INPAINT_CACHE_CHECK", 10)

    cached_run = (
        None
        if force or active_asset is None
        else is_stage_cache_hit(
            db,
            page_id=page.id,
            stage_name="inpainting",
            input_hash=input_hash,
            provider=provider.name,
            provider_version=provider.version,
        )
    )
    if cached_run is not None and active_asset is not None:
        try:
            active_file = file_store.from_relative_path(active_asset.file_path)
            if active_file.exists():
                record_stage_run(
                    db=db,
                    job_id=job_id,
                    page_id=page.id,
                    stage_name="inpainting",
                    status="cached",
                    input_hash=input_hash,
                    provider=provider.name,
                    provider_version=provider.version,
                    output_ref=cached_run.output_ref,
                    started_at=started_at,
                )
                db.commit()
                logger.info(f"[CACHE HIT] Page {page.id}: inpainting skipped (version={active_asset.version})")
                if progress_callback:
                    progress_callback("INPAINT_CACHED", 100)
                return dict(active_asset.metadata_json or {})
        except Exception:
            pass

    if progress_callback:
        progress_callback("INPAINTING", 25)

    should_skip_high_risk = (
        (req_method == "auto")
        and bool(settings.INPAINT_SKIP_HIGH_RISK_IN_AUTO)
        and (not allow_high_risk)
    )

    prior_meta: Dict[str, Any] = dict((active_asset.metadata_json or {}) if merging_incremental and active_asset else {})
    prior_results_by_id: Dict[str, Dict[str, Any]] = {
        str(r["bubble_id"]): dict(r)
        for r in (prior_meta.get("bubbles") or [])
        if r.get("bubble_id")
    }
    prior_undone = set(prior_meta.get("undone_bubble_ids") or [])

    with Image.open(orig_path) as raw_orig:
        orig_img = raw_orig.convert("RGB")

    if merging_incremental and active_asset is not None:
        active_inp_path = file_store.from_relative_path(active_asset.file_path)
        with Image.open(active_inp_path) as cur_inp:
            work_img = cur_inp.convert("RGB")
        if active_mask_asset is not None and file_store.from_relative_path(active_mask_asset.file_path).exists():
            active_mask_path = file_store.from_relative_path(active_mask_asset.file_path)
            with Image.open(active_mask_path) as cur_m:
                work_mask = cur_m.convert("L")
        else:
            work_mask = Image.new("L", work_img.size, 0)
    else:
        work_img = orig_img.copy()
        work_mask = Image.new("L", orig_img.size, 0)

    total_targets = len(target_bubbles)
    target_id_set = {b.id for b in target_bubbles}
    target_results_by_id: Dict[str, Dict[str, Any]] = {}
    warnings: List[str] = []

    try:
        # When incrementally overwriting specific target bubbles, restore their own pixels from orig_img first
        if merging_incremental and target_bubbles:
            orig_arr = np.asarray(orig_img, dtype=np.uint8)
            work_arr = np.asarray(work_img, dtype=np.uint8).copy()
            mask_arr = np.asarray(work_mask, dtype=np.uint8).copy()
            kept_active_mask = np.zeros((orig_img.height, orig_img.width), dtype=bool)
            for bid, prev_r in prior_results_by_id.items():
                if bid in target_id_set or not prev_r.get("inpainted"):
                    continue
                other_b = bubble_by_id.get(bid)
                if not other_b:
                    continue
                regs = (other_b.geometry or {}).get("text_regions") or [(other_b.geometry or {}).get("bbox")]
                for rg in regs:
                    cb = clamp_box_to_image(rg, orig_img.width, orig_img.height) if rg else None
                    if cb:
                        kept_active_mask[cb[1]:cb[3], cb[0]:cb[2]] = True
            kept_active_mask &= (mask_arr > 0)

            for b in target_bubbles:
                bb = clamp_box_to_image((b.geometry or {}).get("bbox") or [], orig_img.width, orig_img.height)
                if bb is None:
                    continue
                bx1, by1, bx2, by2 = bb
                sub_restore = ~kept_active_mask[by1:by2, bx1:bx2]
                work_arr[by1:by2, bx1:bx2][sub_restore] = orig_arr[by1:by2, bx1:bx2][sub_restore]
                mask_arr[by1:by2, bx1:bx2][sub_restore] = 0

            work_img.close()
            work_mask.close()
            work_img = Image.fromarray(work_arr, mode="RGB")
            work_mask = Image.fromarray(mask_arr, mode="L")

        for idx, b in enumerate(target_bubbles, start=1):
            if check_cancelled and check_cancelled():
                from app.pipeline.orchestrator import JobCancelledException
                raise JobCancelledException(f"Inpainting cancelled at bubble {idx}/{total_targets}")

            try:
                analyzed, composited_crop, method_used, quality_flag, reason, elapsed_ms = (
                    run_bubble_inpaint_on_crop(
                        orig_img,
                        b.geometry or {},
                        b.bubble_type,
                        provider,
                        settings,
                        requested_method=req_method,
                        dilate_px=eff_dilate,
                        skip_high_risk=should_skip_high_risk,
                        check_post_border_loss=True,
                    )
                )
                if analyzed is None:
                    target_results_by_id[b.id] = {
                        "bubble_id": b.id,
                        "bubble_type": b.bubble_type,
                        "region_class": "unknown",
                        "method_used": "skipped",
                        "quality_flag": "needs_review",
                        "reason": "invalid_bbox",
                        "dilate_px": eff_dilate,
                        "mask_pixel_count": 0,
                        "mask_bbox_ratio": 0.0,
                        "border_preserved_ratio": None,
                        "panel_preserved_ratio": None,
                        "interior_method": "none",
                        "skipped_for_risk": False,
                        "reverted_due_to_risk": False,
                        "risk_reasons": [],
                        "undone": False,
                        "duration_ms": elapsed_ms,
                        "inpainted": False,
                        "used_fallback_rect": False,
                    }
                    warnings.append(f"Bubble {b.id}: skipped due to invalid bbox.")
                    continue

                mask_px = int(np.count_nonzero(analyzed.mask_crop))
                if composited_crop is not None and mask_px > 0 and not analyzed.skipped_for_risk:
                    cx1, cy1, cx2, cy2 = analyzed.crop_box
                    # Paste strictly masked pixels onto work_img (never clobber adjacent kept bubbles outside mask!)
                    prev_crop_arr = np.asarray(work_img.crop((cx1, cy1, cx2, cy2)).convert("RGB"), dtype=np.uint8)
                    comp_arr = np.asarray(composited_crop, dtype=np.uint8)
                    m_bool = analyzed.mask_crop > 0
                    merged_crop_arr = prev_crop_arr.copy()
                    merged_crop_arr[m_bool] = comp_arr[m_bool]
                    merged_crop_pil = Image.fromarray(merged_crop_arr, mode="RGB")
                    work_img.paste(merged_crop_pil, (cx1, cy1))
                    merged_crop_pil.close()
                    composited_crop.close()

                    prev_mask_crop = work_mask.crop((cx1, cy1, cx2, cy2))
                    merged_mask_arr = np.maximum(
                        np.asarray(prev_mask_crop, dtype=np.uint8),
                        analyzed.mask_crop,
                    )
                    prev_mask_crop.close()
                    merged_mask_pil = Image.fromarray(merged_mask_arr, mode="L")
                    work_mask.paste(merged_mask_pil, (cx1, cy1))
                    merged_mask_pil.close()
                    did_inpaint = True
                else:
                    if composited_crop is not None:
                        composited_crop.close()
                    did_inpaint = False

                if quality_flag == "needs_review":
                    warnings.append(
                        f"Bubble {b.id} ({b.bubble_type}): {reason or 'needs_review'} "
                        f"[class={analyzed.metrics.region_class}, std={analyzed.metrics.ring_std}]"
                    )

                target_results_by_id[b.id] = {
                    "bubble_id": b.id,
                    "bubble_type": b.bubble_type,
                    "region_class": analyzed.metrics.region_class,
                    "method_used": method_used,
                    "quality_flag": quality_flag,
                    "reason": reason,
                    "ring_std": analyzed.metrics.ring_std,
                    "ring_mad": analyzed.metrics.ring_mad,
                    "raw_ring_std": analyzed.metrics.raw_ring_std,
                    "raw_dominant_ratio": analyzed.metrics.raw_dominant_ratio,
                    "ring_trimmed_ratio": analyzed.metrics.ring_trimmed_ratio,
                    "ellipse_applied": analyzed.metrics.ellipse_applied,
                    "dominant_ratio": analyzed.metrics.dominant_ratio,
                    "edge_density": analyzed.metrics.edge_density,
                    "dilate_px": eff_dilate,
                    "mask_pixel_count": 0 if analyzed.skipped_for_risk else mask_px,
                    "mask_bbox_ratio": analyzed.metrics.mask_bbox_ratio,
                    "border_preserved_ratio": analyzed.border_preserved_ratio,
                    "panel_preserved_ratio": analyzed.panel_preserved_ratio,
                    "residual_dark_px": analyzed.residual_dark_px,
                    "residual_roi_px": analyzed.residual_roi_px,
                    "residual_text_ratio": analyzed.residual_text_ratio,
                    "interior_method": analyzed.interior_method,
                    "skipped_for_risk": analyzed.skipped_for_risk,
                    "reverted_due_to_risk": analyzed.reverted_due_to_risk,
                    "risk_reasons": list(analyzed.risk_reasons),
                    "undone": False,
                    "duration_ms": elapsed_ms,
                    "inpainted": did_inpaint,
                    "used_fallback_rect": analyzed.used_fallback_rect,
                }
            except Exception as exc:
                logger.warning(f"[INPAINT] Bubble {b.id} on page {page.id} failed cleanly: {exc}")
                warnings.append(f"Bubble {b.id}: failed cleanly ({exc})")
                target_results_by_id[b.id] = {
                    "bubble_id": b.id,
                    "bubble_type": b.bubble_type,
                    "region_class": "unknown",
                    "method_used": "failed",
                    "quality_flag": "failed",
                    "reason": "bubble_exception",
                    "dilate_px": eff_dilate,
                    "mask_pixel_count": 0,
                    "mask_bbox_ratio": 0.0,
                    "border_preserved_ratio": None,
                    "panel_preserved_ratio": None,
                    "interior_method": "none",
                    "skipped_for_risk": False,
                    "reverted_due_to_risk": False,
                    "risk_reasons": [],
                    "undone": False,
                    "duration_ms": 0.0,
                    "inpainted": False,
                    "used_fallback_rect": False,
                    "error": str(exc),
                }

            if progress_callback and total_targets > 0:
                pct = 25 + int((idx / total_targets) * 60)
                progress_callback("INPAINTING", pct)

        # Combine merged results in reading order if incremental, else target list order
        if merging_incremental:
            merged_by_id = dict(prior_results_by_id)
            merged_by_id.update(target_results_by_id)
            bubble_results: List[Dict[str, Any]] = [
                merged_by_id[b.id] for b in all_bubbles if b.id in merged_by_id
            ]
            undone_bubble_ids = sorted(b_id for b_id in prior_undone if b_id not in target_id_set)
            # Reconstruct skipped lists relative to full page cleanly
            ignored_skipped_ids = [b.id for b in all_bubbles if getattr(b, "is_ignored", False)]
            excluded_type_skipped_ids = [
                b.id
                for b in all_bubbles
                if not getattr(b, "is_ignored", False) and b.id not in merged_by_id
            ]
        else:
            bubble_results = [target_results_by_id[b.id] for b in target_bubbles if b.id in target_results_by_id]
            undone_bubble_ids = []

        risk_skipped_ids = [
            str(r["bubble_id"]) for r in bubble_results if r.get("skipped_for_risk")
        ]
        if risk_skipped_ids:
            warnings.insert(0, f"{len(risk_skipped_ids)} vùng chưa xóa vì có rủi ro.")

        succeeded_bubbles = sum(1 for r in bubble_results if r.get("inpainted"))
        needs_review_count = sum(1 for r in bubble_results if r.get("quality_flag") in ("needs_review", "failed"))

        chapter = page.chapter
        page_dir = get_page_dir(
            file_store.root_path,
            chapter.project_id,
            chapter.chapter_number,
            page.page_number,
        )
        page_dir.mkdir(parents=True, exist_ok=True)

        max_ver_existing = db.scalar(
            select(func.max(Asset.version)).where(
                Asset.page_id == page.id,
                Asset.asset_type.in_(["inpainted", "mask"]),
            )
        )
        next_version = int(max_ver_existing or 0) + 1

        inpainted_path = page_dir / f"inpainted_v{next_version}.png"
        mask_path = page_dir / f"mask_v{next_version}.png"

        inp_buf = io.BytesIO()
        work_img.save(inp_buf, format="PNG")
        inp_bytes = inp_buf.getvalue()
        file_store.write_bytes(inpainted_path, inp_bytes)
        inp_checksum = hashlib.sha256(inp_bytes).hexdigest()

        mask_buf = io.BytesIO()
        work_mask.save(mask_buf, format="PNG")
        mask_bytes = mask_buf.getvalue()
        file_store.write_bytes(mask_path, mask_bytes)
        mask_checksum = hashlib.sha256(mask_bytes).hexdigest()
    finally:
        orig_img.close()
        work_img.close()
        work_mask.close()
        if page.height >= settings.TILE_TRIGGER_HEIGHT:
            gc.collect()

    if progress_callback:
        progress_callback("SAVING_INPAINT_ASSETS", 92)

    prev_active = list(
        db.scalars(
            select(Asset).where(
                Asset.page_id == page.id,
                Asset.asset_type.in_(["inpainted", "mask"]),
                Asset.status.in_(["active", "invalidated"]),
            )
        ).all()
    )
    for prev in prev_active:
        prev.status = "archived"

    total_duration_ms = round((time.perf_counter() - t_stage_start) * 1000.0, 2)

    meta_payload: Dict[str, Any] = {
        "provider": provider.name,
        "provider_version": provider.version,
        "mask_algo_version": MASK_ALGO_VERSION,
        "classifier_version": CLASSIFIER_VERSION,
        "method": req_method,
        "dilate_px": eff_dilate,
        "include_types": eff_include_types,
        "input_hash": input_hash,
        "total_duration_ms": total_duration_ms,
        "inpainted_count": succeeded_bubbles,
        "needs_review_count": needs_review_count,
        "ignored_skipped_ids": ignored_skipped_ids,
        "excluded_type_skipped_ids": excluded_type_skipped_ids,
        "risk_skipped_ids": risk_skipped_ids,
        "risk_skipped_count": len(risk_skipped_ids),
        "undone_bubble_ids": undone_bubble_ids,
        "warnings": warnings,
        "bubbles": bubble_results,
    }

    inpainted_rel = file_store.to_relative_path(inpainted_path)
    mask_rel = file_store.to_relative_path(mask_path)

    inp_asset = Asset(
        page_id=page.id,
        asset_type="inpainted",
        file_path=inpainted_rel,
        mime_type="image/png",
        checksum=inp_checksum,
        version=next_version,
        status="active",
        metadata_json=meta_payload,
    )
    mask_asset = Asset(
        page_id=page.id,
        asset_type="mask",
        file_path=mask_rel,
        mime_type="image/png",
        checksum=mask_checksum,
        version=next_version,
        status="active",
        metadata_json=meta_payload,
    )
    db.add(inp_asset)
    db.add(mask_asset)
    db.flush()

    res_by_id = {str(r["bubble_id"]): r for r in bubble_results}
    for b in all_bubbles:
        row = res_by_id.get(b.id)
        if row and row.get("inpainted"):
            b.mask_path = mask_rel
            b.updated_at = utc_now()
        elif b.id in target_id_set:
            b.mask_path = None
            b.updated_at = utc_now()

    prune_old_inpaint_assets(db, page.id, settings.INPAINT_MAX_ASSET_VERSIONS, file_store)
    invalidate_downstream_runs(db, page.id, ["typesetting"])

    output_ref = json.dumps(
        {
            "version": next_version,
            "inpainted_path": inpainted_rel,
            "mask_path": mask_rel,
            "inpainted_count": succeeded_bubbles,
            "needs_review_count": needs_review_count,
            "risk_skipped_count": len(risk_skipped_ids),
            "total_duration_ms": total_duration_ms,
        },
        ensure_ascii=False,
    )
    record_stage_run(
        db=db,
        job_id=job_id,
        page_id=page.id,
        stage_name="inpainting",
        status="completed",
        input_hash=input_hash,
        provider=provider.name,
        provider_version=provider.version,
        output_ref=output_ref,
        started_at=started_at,
    )
    db.commit()

    if _sha256_file(orig_path) != page.checksum:
        logger.error(f"[SAFETY] Original image checksum mismatch detected on page {page.id}!")

    logger.info(
        f"[STAGE] Page {page.id}: inpainting complete "
        f"(v={next_version}, inpainted={succeeded_bubbles}/{len(bubble_results)}, "
        f"risk_skipped={len(risk_skipped_ids)}, ignored_skipped={len(ignored_skipped_ids)}, ms={total_duration_ms})"
    )
    if progress_callback:
        progress_callback("INPAINT_DONE", 100)
    return meta_payload
