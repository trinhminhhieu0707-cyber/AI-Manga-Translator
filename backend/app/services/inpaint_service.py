"""
Business logic for M3 asset lifecycle, cache invalidation, version pruning,
info inspection, restoring whole pages, and per-bubble partial undo.
"""

from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
import numpy as np
from PIL import Image
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.config import get_settings
from app.core.exceptions import FileValidationError, NotFoundError
from app.engines.inpainting import MASK_ALGO_VERSION, clamp_box_to_image
from app.models.asset import Asset
from app.models.base import utc_now
from app.models.bubble import Bubble
from app.models.page import Page
from app.models.processing_run import ProcessingRun
from app.pipeline.pipeline_context import sha256_json
from app.pipeline.stages.base import get_latest_stage_run, record_stage_run
from app.schemas.inpaint import (
    BubbleInpaintResultResponse,
    PageInpaintInfoResponse,
)
from app.storage.file_store import FileStore
from app.storage.paths import get_page_dir


def invalidate_inpaint_assets_for_page(
    db: Session,
    page_id: str,
    reason: str = "bubble_modified",
) -> int:
    """Mark currently active inpainted/mask assets on a page as invalidated without deleting history."""
    stmt = select(Asset).where(
        Asset.page_id == page_id,
        Asset.asset_type.in_(["inpainted", "mask"]),
        Asset.status == "active",
    )
    active_assets = list(db.scalars(stmt).all())
    for asset in active_assets:
        asset.status = "invalidated"
        meta = dict(asset.metadata_json or {})
        meta["invalidated_reason"] = reason
        meta["invalidated_at"] = utc_now().isoformat()
        asset.metadata_json = meta
    return len(active_assets)


def prune_old_inpaint_assets(
    db: Session,
    page_id: str,
    max_versions: int,
    file_store: FileStore,
) -> int:
    """
    Enforce retention limit (INPAINT_MAX_ASSET_VERSIONS) by deleting oldest historical
    inpainted/mask asset versions from both disk and DB.
    """
    keep_limit = max(1, int(max_versions))
    stmt = (
        select(Asset)
        .where(
            Asset.page_id == page_id,
            Asset.asset_type.in_(["inpainted", "mask"]),
        )
        .order_by(Asset.version.desc(), Asset.created_at.desc())
    )
    all_assets = list(db.scalars(stmt).all())
    versions_desc: List[int] = []
    for asset in all_assets:
        if asset.version not in versions_desc:
            versions_desc.append(asset.version)

    if len(versions_desc) <= keep_limit:
        return 0

    stale_versions = set(versions_desc[keep_limit:])
    deleted_count = 0
    for asset in all_assets:
        if asset.version in stale_versions:
            try:
                file_path = file_store.from_relative_path(asset.file_path)
                file_store.delete_file(file_path)
            except Exception:
                pass
            db.delete(asset)
            deleted_count += 1
    return deleted_count


def _latest_asset_by_type(
    assets: List[Asset],
    asset_type: str,
    *,
    allowed_statuses: Tuple[str, ...] = ("active", "invalidated"),
) -> Optional[Asset]:
    candidates = [
        a for a in assets
        if a.asset_type == asset_type and a.status in allowed_statuses
    ]
    if not candidates:
        return None
    candidates.sort(key=lambda a: (a.version, a.created_at), reverse=True)
    return candidates[0]


def get_page_inpaint_info(db: Session, page_id: str) -> PageInpaintInfoResponse:
    page = db.get(Page, page_id)
    if not page:
        raise NotFoundError("Page", page_id)

    settings = get_settings()
    stmt = (
        select(Asset)
        .where(
            Asset.page_id == page_id,
            Asset.asset_type.in_(["inpainted", "mask"]),
        )
        .order_by(Asset.version.desc(), Asset.created_at.desc())
    )
    assets = list(db.scalars(stmt).all())

    versions_distinct = {a.version for a in assets if a.asset_type == "inpainted"}
    active_inp = _latest_asset_by_type(assets, "inpainted", allowed_statuses=("active", "invalidated"))
    active_mask = _latest_asset_by_type(assets, "mask", allowed_statuses=("active", "invalidated"))
    latest_run = get_latest_stage_run(db, page_id, "inpainting")

    if active_inp is not None:
        meta: Dict[str, Any] = dict(active_inp.metadata_json or {})
        algo_stale = meta.get("mask_algo_version") != MASK_ALGO_VERSION
        run_invalidated = bool(latest_run and latest_run.status == "invalidated")
        is_invalidated = (active_inp.status == "invalidated") or run_invalidated or algo_stale
        status = "invalidated" if is_invalidated else "active"
        warnings_list = list(meta.get("warnings") or [])
        if algo_stale:
            stale_msg = "Thuật toán xóa chữ đã được nâng cấp; kết quả cũ đã hết hiệu lực, hãy chạy lại để cập nhật."
            if stale_msg not in warnings_list:
                warnings_list.insert(0, stale_msg)
        raw_bubbles = meta.get("bubbles") or []
        bubbles = [BubbleInpaintResultResponse(**b) for b in raw_bubbles]
        risk_skipped_ids = list(
            meta.get("risk_skipped_ids")
            or [b.bubble_id for b in bubbles if b.skipped_for_risk]
        )
        undone_ids = list(
            meta.get("undone_bubble_ids")
            or [b.bubble_id for b in bubbles if b.undone]
        )
        ignored_ids = set(
            db.scalars(
                select(Bubble.id).where(Bubble.page_id == page_id, Bubble.is_ignored == True)  # noqa: E712
            ).all()
        )
        if bubbles:
            active_needs_review_count = sum(
                1
                for b in bubbles
                if b.bubble_id not in ignored_ids
                and (
                    b.skipped_for_risk
                    or b.reverted_due_to_risk
                    or b.quality_flag in ("needs_review", "failed")
                )
            )
        else:
            active_needs_review_count = int(meta.get("needs_review_count", 0))
        return PageInpaintInfoResponse(
            page_id=page_id,
            status=status,
            invalidated=is_invalidated,
            has_inpainted=True,
            has_mask=active_mask is not None,
            active_version=active_inp.version,
            versions_kept=len(versions_distinct),
            max_versions=settings.INPAINT_MAX_ASSET_VERSIONS,
            inpainted_url=f"/api/v1/pages/{page_id}/inpainted?v={active_inp.version}",
            mask_url=f"/api/v1/pages/{page_id}/mask?v={active_mask.version}" if active_mask else None,
            inpainted_checksum=active_inp.checksum,
            mask_checksum=active_mask.checksum if active_mask else None,
            provider=meta.get("provider"),
            provider_version=meta.get("provider_version"),
            method=meta.get("method"),
            dilate_px=meta.get("dilate_px"),
            include_types=list(meta.get("include_types") or []),
            input_hash=meta.get("input_hash"),
            total_duration_ms=meta.get("total_duration_ms"),
            inpainted_count=int(meta.get("inpainted_count", sum(1 for b in bubbles if b.inpainted))),
            needs_review_count=active_needs_review_count,
            ignored_skipped_ids=list(meta.get("ignored_skipped_ids") or []),
            excluded_type_skipped_ids=list(meta.get("excluded_type_skipped_ids") or []),
            risk_skipped_ids=risk_skipped_ids,
            risk_skipped_count=len(risk_skipped_ids),
            undone_bubble_ids=undone_ids,
            warnings=warnings_list,
            bubbles=bubbles,
            updated_at=active_inp.created_at,
        )

    has_restored = any(a.status == "restored" for a in assets if a.asset_type == "inpainted")
    return PageInpaintInfoResponse(
        page_id=page_id,
        status="restored" if has_restored else "none",
        invalidated=False,
        has_inpainted=False,
        has_mask=False,
        active_version=None,
        versions_kept=len(versions_distinct),
        max_versions=settings.INPAINT_MAX_ASSET_VERSIONS,
    )


def get_page_inpainted_asset_path(
    db: Session,
    page_id: str,
    file_store: FileStore,
) -> Tuple[Path, str, Asset]:
    page = db.get(Page, page_id)
    if not page:
        raise NotFoundError("Page", page_id)

    assets = list(
        db.scalars(
            select(Asset).where(
                Asset.page_id == page_id,
                Asset.asset_type == "inpainted",
            )
        ).all()
    )
    asset = _latest_asset_by_type(assets, "inpainted", allowed_statuses=("active", "invalidated"))
    if not asset:
        raise NotFoundError("Inpainted asset", page_id)

    abs_path = file_store.from_relative_path(asset.file_path)
    if not abs_path.exists():
        raise NotFoundError("Inpainted file on disk", asset.file_path)
    return abs_path, asset.mime_type, asset


def get_page_mask_asset_path(
    db: Session,
    page_id: str,
    file_store: FileStore,
) -> Tuple[Path, str, Asset]:
    page = db.get(Page, page_id)
    if not page:
        raise NotFoundError("Page", page_id)

    assets = list(
        db.scalars(
            select(Asset).where(
                Asset.page_id == page_id,
                Asset.asset_type == "mask",
            )
        ).all()
    )
    asset = _latest_asset_by_type(assets, "mask", allowed_statuses=("active", "invalidated"))
    if not asset:
        raise NotFoundError("Mask asset", page_id)

    abs_path = file_store.from_relative_path(asset.file_path)
    if not abs_path.exists():
        raise NotFoundError("Mask file on disk", asset.file_path)
    return abs_path, asset.mime_type, asset


def restore_page_inpaint(
    db: Session,
    page_id: str,
    file_store: FileStore,
    *,
    purge_files: bool = False,
) -> PageInpaintInfoResponse:
    """
    Restore a page cleanly back to its unmodified original image.
    By default keeps historical asset files on disk and marks them status='restored';
    invalidates downstream typesetting runs.
    """
    page = db.get(Page, page_id)
    if not page:
        raise NotFoundError("Page", page_id)

    stmt = select(Asset).where(
        Asset.page_id == page_id,
        Asset.asset_type.in_(["inpainted", "mask"]),
        Asset.status.in_(["active", "invalidated"]),
    )
    targets = list(db.scalars(stmt).all())
    for asset in targets:
        if purge_files:
            try:
                file_path = file_store.from_relative_path(asset.file_path)
                file_store.delete_file(file_path)
            except Exception:
                pass
            db.delete(asset)
        else:
            asset.status = "restored"
            meta = dict(asset.metadata_json or {})
            meta["restored_at"] = utc_now().isoformat()
            asset.metadata_json = meta

    db.execute(
        update(Bubble)
        .where(Bubble.page_id == page_id)
        .values(mask_path=None, updated_at=utc_now())
    )
    db.execute(
        update(ProcessingRun)
        .where(
            ProcessingRun.page_id == page_id,
            ProcessingRun.stage_name.in_(["inpainting", "typesetting"]),
            ProcessingRun.status.in_(["completed", "cached"]),
        )
        .values(status="invalidated")
    )
    db.commit()
    return get_page_inpaint_info(db, page_id)


def restore_single_bubble_inpaint(
    db: Session,
    page_id: str,
    bubble_id: str,
    file_store: FileStore,
) -> PageInpaintInfoResponse:
    """
    Undo Remove Text ONLY for a single bubble on an inpainted page:
    - Restores original pixels for this bubble (protecting overlapping kept bubbles).
    - Updates `mask`, creates new active/invalidated version `vNext`, updates `input_hash`
      with `undone_bubble_ids`, invalidates stale full-page cache & typesetting runs,
      and transitions to status='restored' if zero bubbles remain inpainted.
    """
    page = db.get(Page, page_id)
    if not page:
        raise NotFoundError("Page", page_id)

    bubble = db.get(Bubble, bubble_id)
    if not bubble or bubble.page_id != page_id:
        raise NotFoundError("Bubble", bubble_id)

    orig_path = file_store.from_relative_path(page.original_path)
    if not orig_path.exists():
        raise NotFoundError("Image file on disk", page.original_path)

    settings = get_settings()
    assets = list(
        db.scalars(
            select(Asset)
            .where(
                Asset.page_id == page_id,
                Asset.asset_type.in_(["inpainted", "mask"]),
            )
            .order_by(Asset.version.desc(), Asset.created_at.desc())
        ).all()
    )
    active_inp = _latest_asset_by_type(assets, "inpainted", allowed_statuses=("active", "invalidated"))
    active_mask = _latest_asset_by_type(assets, "mask", allowed_statuses=("active", "invalidated"))
    if active_inp is None:
        raise FileValidationError(f"Page '{page_id}' has no active inpainted image to undo.")

    meta: Dict[str, Any] = dict(active_inp.metadata_json or {})
    bubble_rows: List[Dict[str, Any]] = [dict(r) for r in (meta.get("bubbles") or [])]
    target_row = next((r for r in bubble_rows if str(r.get("bubble_id")) == bubble_id), None)

    if target_row is not None and target_row.get("undone") and not target_row.get("inpainted"):
        return get_page_inpaint_info(db, page_id)
    if target_row is None or not target_row.get("inpainted"):
        raise FileValidationError(f"Bubble '{bubble_id}' is not currently erased on page '{page_id}'.")

    inp_file = file_store.from_relative_path(active_inp.file_path)
    if not inp_file.exists():
        raise NotFoundError("Inpainted file on disk", active_inp.file_path)

    all_bubbles = list(db.scalars(select(Bubble).where(Bubble.page_id == page_id)).all())
    bubble_by_id = {b.id: b for b in all_bubbles}

    with Image.open(orig_path) as r_orig, Image.open(inp_file) as r_inp:
        orig_arr = np.asarray(r_orig.convert("RGB"), dtype=np.uint8)
        inp_arr = np.asarray(r_inp.convert("RGB"), dtype=np.uint8).copy()

    h_img, w_img = orig_arr.shape[:2]
    if active_mask is not None and file_store.from_relative_path(active_mask.file_path).exists():
        m_file = file_store.from_relative_path(active_mask.file_path)
        with Image.open(m_file) as r_m:
            mask_arr = np.asarray(r_m.convert("L"), dtype=np.uint8).copy()
    else:
        mask_arr = np.zeros((h_img, w_img), dtype=np.uint8)

    # Protect pixels belonging to OTHER currently-inpainted bubbles so neighbors are never clobbered
    other_protected = np.zeros((h_img, w_img), dtype=bool)
    for row in bubble_rows:
        oid = str(row.get("bubble_id") or "")
        if oid == bubble_id or not row.get("inpainted"):
            continue
        ob = bubble_by_id.get(oid)
        if not ob:
            continue
        regs = (ob.geometry or {}).get("text_regions") or [(ob.geometry or {}).get("bbox")]
        for rg in regs:
            cb = clamp_box_to_image(rg, w_img, h_img) if rg else None
            if cb:
                other_protected[cb[1]:cb[3], cb[0]:cb[2]] = True
    other_protected &= (mask_arr > 0)

    target_bb = clamp_box_to_image((bubble.geometry or {}).get("bbox") or [], w_img, h_img)
    if target_bb is not None:
        bx1, by1, bx2, by2 = target_bb
        restore_mask = ~other_protected[by1:by2, bx1:bx2]
        inp_arr[by1:by2, bx1:bx2][restore_mask] = orig_arr[by1:by2, bx1:bx2][restore_mask]
        mask_arr[by1:by2, bx1:bx2][restore_mask] = 0

    target_row["inpainted"] = False
    target_row["undone"] = True
    target_row["quality_flag"] = "undone"
    target_row["reason"] = "user_undone"
    target_row["mask_pixel_count"] = 0
    target_row["mask_bbox_ratio"] = 0.0
    target_row["skipped_for_risk"] = False
    target_row["reverted_due_to_risk"] = False
    target_row["border_preserved_ratio"] = 1.0
    target_row["panel_preserved_ratio"] = 1.0

    undone_ids = sorted(set(meta.get("undone_bubble_ids") or []) | {bubble_id})
    risk_skipped_ids = [rid for rid in (meta.get("risk_skipped_ids") or []) if rid != bubble_id]
    remaining_inpainted = sum(1 for r in bubble_rows if r.get("inpainted"))
    needs_review_count = sum(
        1 for r in bubble_rows if r.get("quality_flag") in ("needs_review", "failed")
    )

    bubble.mask_path = None
    bubble.updated_at = utc_now()

    # Always invalidate stale pre-undo inpainting/typesetting runs so cache never falsely hits old full-page hash
    db.execute(
        update(ProcessingRun)
        .where(
            ProcessingRun.page_id == page_id,
            ProcessingRun.stage_name.in_(["inpainting", "typesetting"]),
            ProcessingRun.status.in_(["completed", "cached"]),
        )
        .values(status="invalidated")
    )

    if remaining_inpainted == 0:
        for asset in assets:
            if asset.status in ("active", "invalidated"):
                asset.status = "restored"
                ameta = dict(asset.metadata_json or {})
                ameta["restored_at"] = utc_now().isoformat()
                ameta["undone_bubble_ids"] = undone_ids
                asset.metadata_json = ameta
        db.execute(
            update(Bubble)
            .where(Bubble.page_id == page_id)
            .values(mask_path=None, updated_at=utc_now())
        )
        db.commit()
        return get_page_inpaint_info(db, page_id)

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
            Asset.page_id == page_id,
            Asset.asset_type.in_(["inpainted", "mask"]),
        )
    )
    next_version = int(max_ver_existing or 0) + 1

    new_inp_path = page_dir / f"inpainted_v{next_version}.png"
    new_mask_path = page_dir / f"mask_v{next_version}.png"

    inp_buf = io.BytesIO()
    out_inp_pil = Image.fromarray(inp_arr, mode="RGB")
    try:
        out_inp_pil.save(inp_buf, format="PNG")
    finally:
        out_inp_pil.close()
    inp_bytes = inp_buf.getvalue()
    file_store.write_bytes(new_inp_path, inp_bytes)
    new_inp_checksum = hashlib.sha256(inp_bytes).hexdigest()

    mask_buf = io.BytesIO()
    out_mask_pil = Image.fromarray(mask_arr, mode="L")
    try:
        out_mask_pil.save(mask_buf, format="PNG")
    finally:
        out_mask_pil.close()
    mask_bytes = mask_buf.getvalue()
    file_store.write_bytes(new_mask_path, mask_bytes)
    new_mask_checksum = hashlib.sha256(mask_bytes).hexdigest()

    new_input_hash = sha256_json(
        {
            "base_input_hash": meta.get("input_hash"),
            "undone_bubble_ids": undone_ids,
            "remaining_inpainted": remaining_inpainted,
        }
    )

    was_invalidated = (active_inp.status == "invalidated")
    new_asset_status = "invalidated" if was_invalidated else "active"
    for prev in assets:
        if prev.status in ("active", "invalidated"):
            prev.status = "archived"

    new_meta = dict(meta)
    new_meta["input_hash"] = new_input_hash
    new_meta["inpainted_count"] = remaining_inpainted
    new_meta["needs_review_count"] = needs_review_count
    new_meta["risk_skipped_ids"] = risk_skipped_ids
    new_meta["risk_skipped_count"] = len(risk_skipped_ids)
    new_meta["undone_bubble_ids"] = undone_ids
    new_meta["bubbles"] = bubble_rows

    new_inp_rel = file_store.to_relative_path(new_inp_path)
    new_mask_rel = file_store.to_relative_path(new_mask_path)

    db.add(
        Asset(
            page_id=page_id,
            asset_type="inpainted",
            file_path=new_inp_rel,
            mime_type="image/png",
            checksum=new_inp_checksum,
            version=next_version,
            status=new_asset_status,
            metadata_json=new_meta,
        )
    )
    db.add(
        Asset(
            page_id=page_id,
            asset_type="mask",
            file_path=new_mask_rel,
            mime_type="image/png",
            checksum=new_mask_checksum,
            version=next_version,
            status=new_asset_status,
            metadata_json=new_meta,
        )
    )
    db.flush()

    res_by_id = {str(r["bubble_id"]): r for r in bubble_rows}
    for b_item in all_bubbles:
        row = res_by_id.get(b_item.id)
        if row and row.get("inpainted"):
            b_item.mask_path = new_mask_rel
            b_item.updated_at = utc_now()

    prune_old_inpaint_assets(db, page_id, settings.INPAINT_MAX_ASSET_VERSIONS, file_store)

    record_stage_run(
        db=db,
        job_id=None,
        page_id=page_id,
        stage_name="inpainting",
        status="invalidated" if was_invalidated else "completed",
        input_hash=new_input_hash,
        provider=meta.get("provider"),
        provider_version=meta.get("provider_version"),
        output_ref=json.dumps(
            {
                "version": next_version,
                "inpainted_path": new_inp_rel,
                "mask_path": new_mask_rel,
                "inpainted_count": remaining_inpainted,
                "undone_bubble_ids": undone_ids,
            },
            ensure_ascii=False,
        ),
    )
    db.commit()
    return get_page_inpaint_info(db, page_id)
