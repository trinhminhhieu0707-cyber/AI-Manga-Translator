"""
M3 Mask Generation, Flood-Fill Bubble Interior Protection, Region Classification,
Risk Guardrails, Post-Condition Reversion, and Inward-Feather Compositing Engine.

Design guarantees:
- Pure OpenCV + NumPy operating strictly on per-bubble crops (RAM-safe for >=10,000px webtoons).
- With bubble_bbox: builds "ruột bubble" first via contour-blocked flood fill around the text
  center (after temporarily ignoring isolated inner glyphs) and erodes >= 3px inward to protect
  circular, rectangular (corners intact!), and spiky bubble borders. Falls back to inscribed
  ellipse ONLY when flood fill fails (open outline / bubble tail).
- Without bubble_bbox: filters out structural through-frame panel lines & edge-intrusion tips,
  detects enclosed dark borders (e.g. round SFX misclassified as text_free), caps dilation
  narrowly (<= INPAINT_NO_BUBBLE_MAX_DILATE_PX) while preserving tiny furigana strokes.
- Never applies solid_fill or shrunk-rect fallback on non-uniform/complex backgrounds.
- Feather compositing stays strictly inside mask_crop (changed_outside_mask == 0 byte-for-byte).
- Objective post-condition check measures dark border / panel line loss and reverts if > threshold.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple
import cv2
import numpy as np
from PIL import Image

from app.config import Settings, get_settings
from app.providers.base import InpaintProvider

MASK_ALGO_VERSION = "2.2.0"
CLASSIFIER_VERSION = "1.3.0"

BBox = Tuple[float, float, float, float]


@dataclass
class RegionMetrics:
    region_class: str  # 'uniform_white' | 'uniform_solid' | 'simple_gradient' | 'complex_bg'
    ring_std: float    # Robust inlier std around median (after trim)
    dominant_ratio: float
    edge_density: float
    median_luma: float
    median_color: Tuple[int, int, int]
    ring_mad: float = 0.0
    ring_raw_std: float = 0.0
    raw_ring_std: float = 0.0
    raw_dominant_ratio: float = 1.0
    ring_trimmed_ratio: float = 0.0
    ellipse_applied: bool = False
    over_trimmed: bool = False
    mask_bbox_ratio: float = 0.0
    excessive_mask_ratio: bool = False


@dataclass
class BubbleMaskAndClassification:
    crop_box: Tuple[int, int, int, int]  # (cx1, cy1, cx2, cy2) in original image pixels
    mask_crop: np.ndarray                # uint8 (H, W) binary 0/255 strictly inside safe text bounds
    metrics: RegionMetrics
    used_fallback_rect: bool = False
    sparse_mask_complex_bg: bool = False
    interior_method: str = "none"        # 'flood_fill' | 'ellipse_fallback' | 'rect_inset' | 'enclosed_flood' | 'none'
    flood_fill_failed: bool = False
    raw_mask_crop: Optional[np.ndarray] = None
    inner_body_crop: Optional[np.ndarray] = None
    risk_reasons: List[str] = field(default_factory=list)
    border_preserved_ratio: Optional[float] = None
    panel_preserved_ratio: Optional[float] = None
    residual_dark_px: Optional[int] = None
    residual_roi_px: Optional[int] = None
    residual_text_ratio: Optional[float] = None
    reverted_due_to_risk: bool = False
    skipped_for_risk: bool = False


def clamp_box_to_image(
    box: Sequence[float],
    width: int,
    height: int,
) -> Optional[Tuple[int, int, int, int]]:
    if len(box) < 4 or width <= 0 or height <= 0:
        return None
    ix1 = max(0, min(width, int(math.floor(float(box[0])))))
    iy1 = max(0, min(height, int(math.floor(float(box[1])))))
    ix2 = max(0, min(width, int(math.ceil(float(box[2])))))
    iy2 = max(0, min(height, int(math.ceil(float(box[3])))))
    if ix2 <= ix1 or iy2 <= iy1:
        return None
    return (ix1, iy1, ix2, iy2)


def _compute_inset_box(
    box: Tuple[int, int, int, int],
    inset_px: int,
) -> Tuple[int, int, int, int]:
    x1, y1, x2, y2 = box
    w = x2 - x1
    h = y2 - y1
    eff_x = min(inset_px, max(0, (w - 2) // 2))
    eff_y = min(inset_px, max(0, (h - 2) // 2))
    return (x1 + eff_x, y1 + eff_y, x2 - eff_x, y2 - eff_y)


def _estimate_interior_seed_rgb(
    rgb_region: np.ndarray,
    allowed: Optional[np.ndarray] = None,
) -> Tuple[np.ndarray, float]:
    """
    Estimate the dominant interior background RGB color robustly using luminance histogram mode
    so dark glyphs (up to ~45% area) or white text in black bubbles never drag the seed away
    from the true interior tone.
    """
    rh, rw = rgb_region.shape[:2]
    if allowed is not None and np.any(allowed):
        pts = rgb_region[allowed > 0]
    else:
        y1, y2 = int(rh * 0.2), max(int(rh * 0.8), int(rh * 0.2) + 1)
        x1, x2 = int(rw * 0.2), max(int(rw * 0.8), int(rw * 0.2) + 1)
        pts = rgb_region[y1:y2, x1:x2].reshape(-1, 3)
        if len(pts) < 16:
            pts = rgb_region.reshape(-1, 3)

    if len(pts) == 0:
        return np.array([255, 255, 255], dtype=np.uint8), 255.0

    luma = 0.299 * pts[:, 0] + 0.587 * pts[:, 1] + 0.114 * pts[:, 2]
    bins = np.clip((luma / 16.0).astype(np.int32), 0, 15)
    counts = np.bincount(bins, minlength=16)
    peak_bin = int(np.argmax(counts))
    mode_pts = pts[np.abs(bins - peak_bin) <= 0]
    if len(mode_pts) < 8:
        mode_pts = pts[np.abs(bins - peak_bin) <= 1]
    if len(mode_pts) == 0:
        mode_pts = pts
    med_rgb = np.median(mode_pts, axis=0)
    seed_rgb = np.clip(np.round(med_rgb), 0, 255).astype(np.uint8)
    seed_luma = float(0.299 * seed_rgb[0] + 0.587 * seed_rgb[1] + 0.114 * seed_rgb[2])
    return seed_rgb, seed_luma


def _detect_structural_lines(
    gray: np.ndarray,
    *,
    protect_tall_blocks: bool = False,
) -> np.ndarray:
    """
    Detect straight through-frame dark panel divider lines horizontally and vertically without
    mistaking vertical glyphs (such as 'ー' or '!!') inside a crop for structural dividers.
    Requires near-full span (>= 85%), touching BOTH opposite ends (>= 70%), or (when
    `protect_tall_blocks=True` on open non-bubble regions) continuous solid spans >= 100px.
    """
    gh, gw = gray.shape[:2]
    out = np.zeros((gh, gw), dtype=bool)
    if gh < 12 or gw < 12:
        return out

    dark = (gray < 155).astype(np.uint8) * 255

    # Vertical through-frame lines
    if gh >= 24:
        v_len = max(22, int(round(gh * 0.70)))
        v_bridged = cv2.morphologyEx(dark, cv2.MORPH_CLOSE, np.ones((3, 1), dtype=np.uint8))
        v_raw = cv2.morphologyEx(v_bridged, cv2.MORPH_OPEN, np.ones((v_len, 1), dtype=np.uint8))
        if np.any(v_raw):
            num_l, labels, stats, _ = cv2.connectedComponentsWithStats(v_raw, connectivity=8)
            v_keep = np.zeros((gh, gw), dtype=np.uint8)
            for idx in range(1, num_l):
                cy_c = int(stats[idx, cv2.CC_STAT_TOP])
                cw_c = int(stats[idx, cv2.CC_STAT_WIDTH])
                ch_c = int(stats[idx, cv2.CC_STAT_HEIGHT])
                touches_both = (cy_c <= 4) and (cy_c + ch_c >= gh - 4)
                full_span = ch_c >= int(round(gh * 0.85))
                tall_art = protect_tall_blocks and (ch_c >= max(100, v_len))
                if (touches_both or full_span or tall_art) and cw_c <= max(10, int(round(gw * 0.25))):
                    v_keep[labels == idx] = 255
            if np.any(v_keep):
                v_keep = cv2.dilate(v_keep, np.ones((1, 3), dtype=np.uint8))
                out |= (v_keep > 0) & (gray < 195)

    # Horizontal through-frame lines
    if gw >= 24:
        h_len = max(22, int(round(gw * 0.70)))
        h_bridged = cv2.morphologyEx(dark, cv2.MORPH_CLOSE, np.ones((1, 3), dtype=np.uint8))
        h_raw = cv2.morphologyEx(h_bridged, cv2.MORPH_OPEN, np.ones((1, h_len), dtype=np.uint8))
        if np.any(h_raw):
            num_l, labels, stats, _ = cv2.connectedComponentsWithStats(h_raw, connectivity=8)
            h_keep = np.zeros((gh, gw), dtype=np.uint8)
            for idx in range(1, num_l):
                cx_c = int(stats[idx, cv2.CC_STAT_LEFT])
                cw_c = int(stats[idx, cv2.CC_STAT_WIDTH])
                ch_c = int(stats[idx, cv2.CC_STAT_HEIGHT])
                touches_both = (cx_c <= 4) and (cx_c + cw_c >= gw - 4)
                full_span = cw_c >= int(round(gw * 0.85))
                wide_art = protect_tall_blocks and (cw_c >= max(100, h_len))
                if (touches_both or full_span or wide_art) and ch_c <= max(10, int(round(gh * 0.25))):
                    h_keep[labels == idx] = 255
            if np.any(h_keep):
                h_keep = cv2.dilate(h_keep, np.ones((3, 1), dtype=np.uint8))
                out |= (h_keep > 0) & (gray < 195)

    return out


def _extract_perimeter_wall_barrier(
    sub_rgb: np.ndarray,
    seed_rgb: np.ndarray,
    seed_luma: float,
    outer_shell: np.ndarray,
    wall_delta: int,
    *,
    mode: str = "ink",
    close_perimeter_only: bool = False,
) -> np.ndarray:
    """
    Extract border wall components connected to `outer_shell` with 4-connectivity so light JPEG
    ringing halos and diagonal anti-aliasing pixels do not fuse interior glyphs (e.g. thick SFX 'ボ')
    or bright internal clouds (transparent speech bubbles) into the bubble outline wall.
    """
    sub_gray = cv2.cvtColor(sub_rgb, cv2.COLOR_RGB2GRAY)
    chan_delta = np.max(np.abs(sub_rgb.astype(np.int16) - seed_rgb.astype(np.int16)), axis=2)

    if mode == "ink":
        strong_delta = max(35, int(wall_delta) + 8)
        if seed_luma >= 115.0:
            raw_barrier = (sub_gray < min(165.0, seed_luma - 28.0)) & (chan_delta >= strong_delta)
        else:
            raw_barrier = (sub_gray > max(150.0, seed_luma + 35.0)) & (chan_delta >= strong_delta)
        conn = 8
    else:
        raw_barrier = chan_delta >= wall_delta
        conn = 4

    if not np.any(raw_barrier & outer_shell):
        return np.zeros(sub_gray.shape, dtype=bool)

    _nl, blabels = cv2.connectedComponents(raw_barrier.astype(np.uint8), connectivity=conn)
    shell_labels = set(np.unique(blabels[raw_barrier & outer_shell])) - {0}
    if not shell_labels:
        return np.zeros(sub_gray.shape, dtype=bool)

    wall_barrier = np.isin(blabels, list(shell_labels))
    if close_perimeter_only:
        closed = cv2.morphologyEx(wall_barrier.astype(np.uint8) * 255, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8)) > 0
        # Confine morphological close strictly within 2px of outer_shell so inner strokes never fuse!
        shell_band = cv2.dilate(outer_shell.astype(np.uint8) * 255, np.ones((5, 5), np.uint8)) > 0
        wall_barrier = wall_barrier | (closed & shell_band)
    return wall_barrier


def _run_perimeter_flood_interior(
    *,
    sub_rgb: np.ndarray,
    sub_core: np.ndarray,
    lbx1: int,
    lby1: int,
    lbx2: int,
    lby2: int,
    crop_in_img_bounds: Tuple[int, int, int, int],
    img_w: int,
    img_h: int,
    sx1: int,
    sy1: int,
    sx2: int,
    sy2: int,
    settings: Settings,
    shell_rim: Optional[int] = None,
    max_leaked_frac_closed: float = 0.16,
    max_leaked_frac_one_open: float = 0.38,
    min_filled: float = 0.16,
    max_filled: float = 0.98,
    require_three_wall_sides: bool = False,
) -> Tuple[Optional[np.ndarray], np.ndarray, bool]:
    """
    Shared flood-fill interior builder used BOTH when `bubble_bbox` is present and for enclosed
    manual/text_free bubbles (`bubble_bbox is None`).
    Returns `(eroded_sub_or_None, best_wall_barrier, had_wall)`.
    """
    sh, sw = sub_rgb.shape[:2]
    bw, bh = max(1, lbx2 - lbx1), max(1, lby2 - lby1)
    cx1, cy1, _, _ = crop_in_img_bounds
    seed_rgb, seed_luma = _estimate_interior_seed_rgb(sub_rgb, sub_core)
    wall_delta = max(24, int(settings.INPAINT_BORDER_WALL_DELTA))

    eff_shell_rim = shell_rim if shell_rim is not None else max(2, min(3, min(bw, bh) // 20))
    inner_clear = _compute_inset_box((lbx1, lby1, lbx2, lby2), eff_shell_rim)
    outer_shell = np.ones((sh, sw), dtype=bool)
    if inner_clear[2] > inner_clear[0] and inner_clear[3] > inner_clear[1]:
        outer_shell[inner_clear[1]:inner_clear[3], inner_clear[0]:inner_clear[2]] = False

    cbb_local = np.zeros((sh, sw), dtype=bool)
    cbb_local[lby1:lby2, lbx1:lbx2] = True
    rim_sides: List[np.ndarray] = []
    top_row = 0 if lby1 > 0 else lby1
    bot_row = (sh - 1) if lby2 < sh else (lby2 - 1)
    left_col = 0 if lbx1 > 0 else lbx1
    right_col = (sw - 1) if lbx2 < sw else (lbx2 - 1)

    if (cy1 + sy1 + top_row) > 0:
        s = np.zeros((sh, sw), dtype=bool)
        s[top_row, lbx1:lbx2] = True
        rim_sides.append(s)
    if (cy1 + sy1 + bot_row + 1) < img_h:
        s = np.zeros((sh, sw), dtype=bool)
        s[bot_row, lbx1:lbx2] = True
        rim_sides.append(s)
    if (cx1 + sx1 + left_col) > 0:
        s = np.zeros((sh, sw), dtype=bool)
        s[lby1:lby2, left_col] = True
        rim_sides.append(s)
    if (cx1 + sx1 + right_col + 1) < img_w:
        s = np.zeros((sh, sw), dtype=bool)
        s[lby1:lby2, right_col] = True
        rim_sides.append(s)

    inset_px = max(3, int(settings.INPAINT_BUBBLE_INTERIOR_INSET_PX))
    ekernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * inset_px + 1, 2 * inset_px + 1))

    any_wall = False
    ink_wall_sides = 0
    best_wall = np.zeros((sh, sw), dtype=bool)
    is_padded_sub = lbx1 > 0 or lby1 > 0 or lbx2 < sw or lby2 < sh

    for mode, close_perim in (("ink", False), ("ink", True), ("soft", True)):
        # Never fall back to soft tone-contrast barrier when an ink outline already exists on >=2 sides:
        # otherwise internal clouds/highlights (e.g. sky clouds inside transparent bubbles) chop the interior!
        if mode == "soft" and ink_wall_sides >= 2:
            continue
        wb = _extract_perimeter_wall_barrier(
            sub_rgb, seed_rgb, seed_luma, outer_shell, wall_delta, mode=mode, close_perimeter_only=close_perim
        )
        if not np.any(wb):
            continue
        any_wall = True
        if not np.any(best_wall):
            best_wall = wb

        b_t = wb[lby1 : min(lby2, lby1 + eff_shell_rim + 2), lbx1:lbx2]
        b_b = wb[max(lby1, lby2 - eff_shell_rim - 2) : lby2, lbx1:lbx2]
        b_l = wb[lby1:lby2, lbx1 : min(lbx2, lbx1 + eff_shell_rim + 2)]
        b_r = wb[lby1:lby2, max(lbx1, lbx2 - eff_shell_rim - 2) : lbx2]
        side_hits = int(np.any(b_t)) + int(np.any(b_b)) + int(np.any(b_l)) + int(np.any(b_r))
        if mode == "ink" and int(np.count_nonzero(wb)) >= 24:
            ink_wall_sides = max(ink_wall_sides, side_hits)

        if require_three_wall_sides and side_hits < 3:
            continue

        passable = (~wb) if is_padded_sub else ((~wb) & cbb_local)
        seed_mask = passable & (sub_core > 0)
        if not np.any(seed_mask):
            seed_mask = passable & (~outer_shell)
        if not np.any(seed_mask):
            continue

        _fl_n, fl_labels = cv2.connectedComponents(passable.astype(np.uint8), connectivity=4)
        seed_vals = fl_labels[seed_mask]
        seed_vals = seed_vals[seed_vals > 0]
        if len(seed_vals) == 0:
            continue
        uniq, ucounts = np.unique(seed_vals, return_counts=True)
        comp = fl_labels == int(uniq[int(np.argmax(ucounts))])

        rim = np.zeros((sh, sw), dtype=bool)
        leaked_sides = 0
        for rs in rim_sides:
            rim |= rs
            r_cnt = max(1, int(np.count_nonzero(rs)))
            if int(np.count_nonzero(comp & rs)) / float(r_cnt) > 0.25:
                leaked_sides += 1

        rim_total = max(1, int(np.count_nonzero(rim)))
        leaked_px = int(np.count_nonzero(comp & rim))
        leaked_frac = leaked_px / float(rim_total)
        filled_frac = float(np.count_nonzero(comp[lby1:lby2, lbx1:lbx2])) / float(max(1, bw * bh))

        one_open_edge_ok = (leaked_sides <= 1 and leaked_frac <= max_leaked_frac_one_open)
        if (leaked_frac <= max_leaked_frac_closed or one_open_edge_ok) and min_filled <= filled_frac <= max_filled:
            comp_u8 = (comp & cbb_local).astype(np.uint8) * 255
            contours, _ = cv2.findContours(comp_u8, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            solid_interior = np.zeros((sh, sw), dtype=np.uint8)
            if contours:
                biggest = max(contours, key=cv2.contourArea)
                cv2.drawContours(solid_interior, [biggest], -1, 255, -1)
            else:
                solid_interior = comp_u8

            wall_pad = cv2.dilate(wb.astype(np.uint8) * 255, ekernel) > 0
            if leaked_sides == 0:
                eroded_sub = (cv2.erode(solid_interior, ekernel) > 0) & (~wall_pad) & cbb_local
            else:
                eroded_sub = (solid_interior > 0) & (~wall_pad) & cbb_local

            if int(np.count_nonzero(eroded_sub)) >= 16:
                return eroded_sub, wb, True

    return None, best_wall, any_wall


def _build_flood_filled_bubble_interior(
    rgb_crop: np.ndarray,
    cbb_crop: Tuple[int, int, int, int],
    regions_mask: np.ndarray,
    crop_box: Tuple[int, int, int, int],
    img_w: int,
    img_h: int,
    settings: Settings,
) -> Tuple[np.ndarray, str, bool, np.ndarray]:
    """
    Build the safe interior ("ruột bubble") inside `bubble_bbox`:
    1) Run shared `_run_perimeter_flood_interior` (4-connected dark ink barrier -> optional perimeter
       close -> soft fallback) so bold glyphs near the rim and bright clouds in transparent bubbles
       never become wall barriers.
    2) Fall back to inscribed ellipse inside inset rectangle ONLY if flood fill fails.
    Returns (inner_body_mask uint8 0/255, interior_method, flood_fill_failed, rect_inner_mask uint8 0/255).
    """
    ch, cw = rgb_crop.shape[:2]
    bx1, by1, bx2, by2 = cbb_crop
    bw = bx2 - bx1
    bh = by2 - by1

    rect_inner_box = _compute_inset_box(cbb_crop, max(1, settings.INPAINT_BUBBLE_BORDER_INSET_PX))
    rx1, ry1, rx2, ry2 = rect_inner_box
    rect_inner_mask = np.zeros((ch, cw), dtype=np.uint8)
    if rx2 > rx1 and ry2 > ry1:
        rect_inner_mask[ry1:ry2, rx1:rx2] = 255
    else:
        rect_inner_mask[by1:by2, bx1:bx2] = 255

    if bw < 12 or bh < 12:
        return rect_inner_mask, "rect_inset", False, rect_inner_mask

    pad_out = 4
    sx1 = max(0, bx1 - pad_out)
    sy1 = max(0, by1 - pad_out)
    sx2 = min(cw, bx2 + pad_out)
    sy2 = min(ch, by2 + pad_out)
    sub_rgb = rgb_crop[sy1:sy2, sx1:sx2]
    sh, sw = sub_rgb.shape[:2]

    lbx1, lby1 = bx1 - sx1, by1 - sy1
    lbx2, lby2 = bx2 - sx1, by2 - sy1
    lrx1, lry1 = rx1 - sx1, ry1 - sy1
    lrx2, lry2 = rx2 - sx1, ry2 - sy1

    sub_core = np.zeros((sh, sw), dtype=np.uint8)
    if lrx2 > lrx1 and lry2 > lry1:
        c_in = _compute_inset_box((lbx1, lby1, lbx2, lby2), max(4, min(bw, bh) // 6))
        if c_in[2] > c_in[0] and c_in[3] > c_in[1]:
            sub_core[c_in[1]:c_in[3], c_in[0]:c_in[2]] = 255
        if np.count_nonzero(sub_core) < 16:
            sub_core[lry1:lry2, lrx1:lrx2] = 255

    eroded_sub, _best_wall, any_wall = _run_perimeter_flood_interior(
        sub_rgb=sub_rgb,
        sub_core=sub_core,
        lbx1=lbx1,
        lby1=lby1,
        lbx2=lbx2,
        lby2=lby2,
        crop_in_img_bounds=crop_box,
        img_w=img_w,
        img_h=img_h,
        sx1=sx1,
        sy1=sy1,
        sx2=sx2,
        sy2=sy2,
        settings=settings,
        shell_rim=max(2, min(3, min(bw, bh) // 20)),
    )
    if eroded_sub is not None:
        flooded_full = np.zeros((ch, cw), dtype=bool)
        flooded_full[sy1:sy2, sx1:sx2] = eroded_sub
        final_inner = (flooded_full & (rect_inner_mask > 0)).astype(np.uint8) * 255
        if int(np.count_nonzero(final_inner)) >= 16:
            return final_inner, "flood_fill", False, rect_inner_mask

    # Fallback ONLY when flood fill fails: inscribed ellipse inside inset box (ONLY if corners differ),
    # while STILL excluding >= inset_px around any detected perimeter ink wall (`_best_wall`).
    wall_guard_full = np.ones((ch, cw), dtype=bool)
    if any_wall and np.any(_best_wall):
        inset_px = max(3, int(settings.INPAINT_BUBBLE_INTERIOR_INSET_PX))
        ekernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * inset_px + 1, 2 * inset_px + 1))
        wall_pad_sub = cv2.dilate(_best_wall.astype(np.uint8) * 255, ekernel) > 0
        wall_guard_full[sy1:sy2, sx1:sx2] = ~wall_pad_sub

    el_m = np.zeros((ch, cw), dtype=np.uint8)
    ecx = (rx1 + rx2) / 2.0
    ecy = (ry1 + ry2) / 2.0
    erx = max(1.0, (rx2 - rx1) / 2.0)
    ery = max(1.0, (ry2 - ry1) / 2.0)
    cv2.ellipse(el_m, (int(round(ecx)), int(round(ecy))), (int(round(erx)), int(round(ery))), 0, 0, 360, 255, -1)
    el_bool = (el_m > 0) & (rect_inner_mask > 0)

    corners = (rect_inner_mask > 0) & (~el_bool)
    use_ellipse = False
    if np.any(corners) and np.any(el_bool):
        in_med = np.median(rgb_crop[el_bool], axis=0)
        c_delta = np.max(np.abs(rgb_crop[corners].astype(np.int16) - in_med.astype(np.int16)), axis=1)
        if float(np.mean(c_delta > settings.INPAINT_ELLIPSE_CORNER_TOL)) >= settings.INPAINT_ELLIPSE_CORNER_MIN_MISMATCH:
            use_ellipse = True

    if use_ellipse:
        guarded_el = el_bool & wall_guard_full
        if int(np.count_nonzero(guarded_el)) >= 16:
            return guarded_el.astype(np.uint8) * 255, "ellipse_fallback", True, rect_inner_mask
        return el_bool.astype(np.uint8) * 255, "ellipse_fallback", True, rect_inner_mask

    guarded_rect = (rect_inner_mask > 0) & wall_guard_full
    if int(np.count_nonzero(guarded_rect)) >= 16:
        return guarded_rect.astype(np.uint8) * 255, "rect_inset", any_wall, rect_inner_mask
    return rect_inner_mask, "rect_inset", any_wall, rect_inner_mask


def _detect_enclosed_interior_without_bubble_bbox(
    rgb_crop: np.ndarray,
    bbox_mask: np.ndarray,
    regions_mask: np.ndarray,
    settings: Settings,
    *,
    crop_box: Optional[Tuple[int, int, int, int]] = None,
    img_w: int = 0,
    img_h: int = 0,
) -> Optional[np.ndarray]:
    """
    For regions WITHOUT bubble_bbox (e.g. a manual adjusted box or round SFX bubble misdetected as text_free):
    run shared `_run_perimeter_flood_interior` with a thin 2..5px perimeter shell and RETR_EXTERNAL solid
    fill so outer characters near the rim (e.g. `!!` or side kana columns) stay inside the protected
    interior while enclosing outline rings remain untouched (`erode >= 3px`).
    """
    ch, cw = rgb_crop.shape[:2]
    b_bool = bbox_mask > 0
    if not np.any(b_bool):
        return None
    ys, xs = np.where(b_bool)
    bx1, by1, bx2, by2 = int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1
    bw, bh = bx2 - bx1, by2 - by1
    if bw < 24 or bh < 24:
        return None

    eff_crop_box = crop_box if crop_box is not None else (0, 0, cw, ch)
    eff_w = img_w if img_w > 0 else cw + 2
    eff_h = img_h if img_h > 0 else ch + 2

    sub_rgb = rgb_crop[by1:by2, bx1:bx2]
    c_in = _compute_inset_box((0, 0, bw, bh), max(5, min(bw, bh) // 6))
    sub_core = np.zeros((bh, bw), dtype=np.uint8)
    if c_in[2] > c_in[0] and c_in[3] > c_in[1]:
        sub_core[c_in[1]:c_in[3], c_in[0]:c_in[2]] = 255
    reg_sub = regions_mask[by1:by2, bx1:bx2] > 0
    if np.any((sub_core > 0) & reg_sub):
        sub_core = ((sub_core > 0) & reg_sub).astype(np.uint8) * 255

    eroded_sub, _, _ = _run_perimeter_flood_interior(
        sub_rgb=sub_rgb,
        sub_core=sub_core,
        lbx1=0,
        lby1=0,
        lbx2=bw,
        lby2=bh,
        crop_in_img_bounds=eff_crop_box,
        img_w=eff_w,
        img_h=eff_h,
        sx1=bx1,
        sy1=by1,
        sx2=bx2,
        sy2=by2,
        settings=settings,
        shell_rim=max(2, min(5, min(bw, bh) // 14)),
        max_leaked_frac_closed=0.14,
        max_leaked_frac_one_open=0.22,
        min_filled=0.15,
        max_filled=0.92,
        require_three_wall_sides=True,
    )
    if eroded_sub is None:
        return None

    out = np.zeros((ch, cw), dtype=np.uint8)
    out[by1:by2, bx1:bx2][eroded_sub] = 255
    return out


def _recover_enclosed_interior_from_center(
    rgb_crop: np.ndarray,
    bbox_mask: np.ndarray,
    regions_mask: np.ndarray,
    settings: Settings,
    *,
    crop_box: Tuple[int, int, int, int],
    img_w: int,
    img_h: int,
) -> Optional[Tuple[np.ndarray, Tuple[int, int, int, int]]]:
    """
    Layer 2 safety net when a speech/narration frame lost its `bubble_bbox`:
    expand an outward search window around `bbox` (`INPAINT_ENCLOSED_SEARCH_MIN..MAX_PAD_PX`),
    flood-fill purely against dark INK walls (`mode='ink'` only, never soft contrast) from the
    center of `bbox`, and accept the recovered enclosure iff it stays sealed against leaks AND
    covers >= `INPAINT_ENCLOSED_MIN_BBOX_COVERAGE` of `bbox` with >= 3 ink wall sides.
    Returns `(inner_body_crop uint8 0/255, recovered_bb_crop)` or `None`.
    """
    ch, cw = rgb_crop.shape[:2]
    b_bool = bbox_mask > 0
    if not np.any(b_bool):
        return None
    ys, xs = np.where(b_bool)
    bx1, by1, bx2, by2 = int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1
    bw, bh = bx2 - bx1, by2 - by1
    if bw < 12 or bh < 12:
        return None

    spad = min(
        int(settings.INPAINT_ENCLOSED_SEARCH_MAX_PAD_PX),
        max(int(settings.INPAINT_ENCLOSED_SEARCH_MIN_PAD_PX), min(bw, bh) // 3),
    )
    sx1 = max(0, bx1 - spad)
    sy1 = max(0, by1 - spad)
    sx2 = min(cw, bx2 + spad)
    sy2 = min(ch, by2 + spad)
    sh, sw = sy2 - sy1, sx2 - sx1
    if sh < 16 or sw < 16:
        return None

    search_rgb = rgb_crop[sy1:sy2, sx1:sx2]
    lbx1, lby1, lbx2, lby2 = bx1 - sx1, by1 - sy1, bx2 - sx1, by2 - sy1
    bbox_local = np.zeros((sh, sw), dtype=bool)
    bbox_local[lby1:lby2, lbx1:lbx2] = True

    c_in = _compute_inset_box((lbx1, lby1, lbx2, lby2), max(2, min(bw, bh) // 5))
    sub_core = np.zeros((sh, sw), dtype=np.uint8)
    if c_in[2] > c_in[0] and c_in[3] > c_in[1]:
        sub_core[c_in[1]:c_in[3], c_in[0]:c_in[2]] = 255
    else:
        sub_core[lby1:lby2, lbx1:lbx2] = 255
    reg_sub = regions_mask[sy1:sy2, sx1:sx2] > 0
    if np.any((sub_core > 0) & reg_sub):
        sub_core = ((sub_core > 0) & reg_sub).astype(np.uint8) * 255

    seed_rgb, seed_luma = _estimate_interior_seed_rgb(search_rgb, sub_core)
    sub_gray = cv2.cvtColor(search_rgb, cv2.COLOR_RGB2GRAY)
    chan_delta = np.max(np.abs(search_rgb.astype(np.int16) - seed_rgb.astype(np.int16)), axis=2)
    wall_delta = max(24, int(settings.INPAINT_BORDER_WALL_DELTA))
    strong_delta = max(35, wall_delta + 8)
    if seed_luma >= 115.0:
        ink_raw = (sub_gray < min(165.0, seed_luma - 28.0)) & (chan_delta >= strong_delta)
    else:
        ink_raw = (sub_gray > max(150.0, seed_luma + 35.0)) & (chan_delta >= strong_delta)

    if not np.any(ink_raw):
        return None

    cx1, cy1, _, _ = crop_box
    rim_sides: List[np.ndarray] = []
    if (cy1 + sy1) > 0:
        s = np.zeros((sh, sw), dtype=bool)
        s[0, :] = True
        rim_sides.append(s)
    if (cy1 + sy2) < img_h:
        s = np.zeros((sh, sw), dtype=bool)
        s[sh - 1, :] = True
        rim_sides.append(s)
    if (cx1 + sx1) > 0:
        s = np.zeros((sh, sw), dtype=bool)
        s[:, 0] = True
        rim_sides.append(s)
    if (cx1 + sx2) < img_w:
        s = np.zeros((sh, sw), dtype=bool)
        s[:, sw - 1] = True
        rim_sides.append(s)

    min_cov = float(settings.INPAINT_ENCLOSED_MIN_BBOX_COVERAGE)
    inset_px = max(3, int(settings.INPAINT_BUBBLE_INTERIOR_INSET_PX))
    ekernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * inset_px + 1, 2 * inset_px + 1))

    closed_outer = cv2.morphologyEx(ink_raw.astype(np.uint8) * 255, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8)) > 0
    wb_candidates = (
        ink_raw,
        ink_raw | (closed_outer & (~reg_sub)),
    )

    for wb in wb_candidates:
        passable = ~wb
        seed_mask = passable & (sub_core > 0)
        if not np.any(seed_mask):
            seed_mask = passable & bbox_local
        if not np.any(seed_mask):
            continue

        _nl, fl_labels = cv2.connectedComponents(passable.astype(np.uint8), connectivity=4)
        seed_vals = fl_labels[seed_mask]
        seed_vals = seed_vals[seed_vals > 0]
        if len(seed_vals) == 0:
            continue
        uniq, ucounts = np.unique(seed_vals, return_counts=True)
        comp = fl_labels == int(uniq[int(np.argmax(ucounts))])

        rim = np.zeros((sh, sw), dtype=bool)
        leaked_sides = 0
        for rs in rim_sides:
            rim |= rs
            r_cnt = max(1, int(np.count_nonzero(rs)))
            if int(np.count_nonzero(comp & rs)) / float(r_cnt) > 0.20:
                leaked_sides += 1
        rim_total = max(1, int(np.count_nonzero(rim)))
        leaked_frac = int(np.count_nonzero(comp & rim)) / float(rim_total)
        if leaked_sides > 1 or leaked_frac > 0.14:
            continue

        comp_u8 = comp.astype(np.uint8) * 255
        contours, _ = cv2.findContours(comp_u8, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        solid_interior = np.zeros((sh, sw), dtype=np.uint8)
        if contours:
            biggest = max(contours, key=cv2.contourArea)
            cv2.drawContours(solid_interior, [biggest], -1, 255, -1)
        else:
            solid_interior = comp_u8

        solid_bool = solid_interior > 0
        filled_frac = float(np.count_nonzero(solid_bool)) / float(max(1, sh * sw))
        if not (0.06 <= filled_frac <= 0.94):
            continue

        coverage = float(np.count_nonzero(solid_bool & bbox_local)) / float(max(1, bw * bh))
        core_cov = (
            float(np.count_nonzero(solid_bool & (sub_core > 0)))
            / float(max(1, int(np.count_nonzero(sub_core > 0))))
        )
        # Allow a smaller sealed bubble inside an over-expanded manual bbox (>= 35% of bbox & >= 75% of center seed)
        sealed_around_center = leaked_sides == 0 and coverage >= 0.35 and core_cov >= 0.75
        if coverage < min_cov and not sealed_around_center:
            continue

        ys_s, xs_s = np.where(solid_bool)
        rx1_s, ry1_s = int(xs_s.min()), int(ys_s.min())
        rx2_s, ry2_s = int(xs_s.max()) + 1, int(ys_s.max()) + 1
        perim = (cv2.dilate(solid_interior, np.ones((5, 5), np.uint8)) > 0) & (~solid_bool)
        perim_walls = perim & wb
        rmid_x = (rx1_s + rx2_s) // 2
        rmid_y = (ry1_s + ry2_s) // 2
        wall_sides = (
            int(np.any(perim_walls[: rmid_y, :]))
            + int(np.any(perim_walls[rmid_y :, :]))
            + int(np.any(perim_walls[:, : rmid_x]))
            + int(np.any(perim_walls[:, rmid_x :]))
        )
        if wall_sides < 3:
            continue

        # Keep ONLY dark wall components bordering the exterior of `solid_interior` so interior
        # dark glyphs inside `solid_interior` are NEVER carved out of `eroded_sub`.
        _wn, w_labels = cv2.connectedComponents(wb.astype(np.uint8), connectivity=8)
        outer_rim_band = (cv2.dilate(solid_interior, np.ones((5, 5), np.uint8)) > 0) & (~solid_bool)
        border_labels = set(np.unique(w_labels[wb & outer_rim_band])) - {0}
        if not border_labels:
            continue
        border_wb = np.isin(w_labels, list(border_labels))

        wall_pad = cv2.dilate(border_wb.astype(np.uint8) * 255, ekernel) > 0
        if leaked_sides == 0:
            eroded_sub = (cv2.erode(solid_interior, ekernel) > 0) & (~wall_pad)
        else:
            eroded_sub = solid_bool & (~wall_pad)

        if int(np.count_nonzero(eroded_sub)) < 16:
            continue

        out = np.zeros((ch, cw), dtype=np.uint8)
        out[sy1:sy2, sx1:sx2][eroded_sub] = 255
        rec_bb_crop = (sx1 + rx1_s, sy1 + ry1_s, sx1 + rx2_s, sy1 + ry2_s)
        return out, rec_bb_crop

    return None


def _build_clean_ring_and_edge_masks(
    rgb_crop: np.ndarray,
    final_mask: np.ndarray,
    bbox_mask: np.ndarray,
    inner_body_mask: np.ndarray,
    allowed_mask: np.ndarray,
    clamped_bubble_bbox: Optional[Tuple[int, int, int, int]],
    crop_box: Tuple[int, int, int, int],
    settings: Settings,
    *,
    rect_inner_mask: Optional[np.ndarray] = None,
    interior_method: str = "none",
) -> Tuple[np.ndarray, np.ndarray, np.ndarray, float, bool]:
    """
    Build background sampling ring restricted to the bubble interior body (when bubble_bbox is known)
    so dark bubble outlines and exterior corner artwork do not inflate variance/outliers, while
    preserving interior screentone/halftone/gradient texture accurately.
    When `interior_method` already traced an enclosed flood-fill contour (`flood_fill`),
    we keep that true shape without superimposing an inscribed ellipse or penalizing roundness as over_trimmed.
    Returns (clean_ring_bool, interior_edge_bool, raw_ring_bool, trimmed_ratio, ellipse_applied).
    """
    ch, cw = rgb_crop.shape[:2]
    cx1, cy1, _, _ = crop_box
    ib_bool = inner_body_mask > 0
    # When flood_fill succeeded, ib_bool is already the wall-protected bubble shape (not an unshaped rect guess)
    if interior_method in ("flood_fill", "enclosed_flood") or rect_inner_mask is None:
        raw_body_bool = ib_bool
    else:
        raw_body_bool = rect_inner_mask > 0
    mask_bool = final_mask > 0
    effective_body = ib_bool.copy()
    ellipse_applied = interior_method == "ellipse_fallback"

    ring_pad = max(3, settings.INPAINT_RING_OUTER_PX)
    ring_kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * ring_pad + 1, 2 * ring_pad + 1))
    outer = cv2.dilate(final_mask, ring_kernel) if np.any(mask_bool) else np.zeros((ch, cw), dtype=np.uint8)

    if np.any(mask_bool):
        raw_ring_bool = (outer > 0) & (~mask_bool) & raw_body_bool
        if np.count_nonzero(raw_ring_bool) < 16:
            raw_ring_bool = (outer > 0) & (~mask_bool)
        if np.count_nonzero(raw_ring_bool) < 8:
            raw_ring_bool = ~mask_bool
    else:
        raw_ring_bool = allowed_mask > 0
        if not np.any(raw_ring_bool):
            raw_ring_bool = bbox_mask > 0

    if clamped_bubble_bbox is not None and np.any(ib_bool):
        # 1. Geometric ellipse fallback check ONLY when flood_fill was not used
        if interior_method not in ("flood_fill", "enclosed_flood"):
            base_for_el = raw_body_bool if np.any(raw_body_bool) else ib_bool
            ys, xs = np.where(base_for_el)
            ib_x1, ib_y1 = int(xs.min()), int(ys.min())
            ib_x2, ib_y2 = int(xs.max()) + 1, int(ys.max()) + 1
            el_m = np.zeros((ch, cw), dtype=np.uint8)
            ecx = (ib_x1 + ib_x2) / 2.0
            ecy = (ib_y1 + ib_y2) / 2.0
            erx = max(1.0, (ib_x2 - ib_x1) / 2.0)
            ery = max(1.0, (ib_y2 - ib_y1) / 2.0)
            cv2.ellipse(el_m, (int(round(ecx)), int(round(ecy))), (int(round(erx)), int(round(ery))), 0, 0, 360, 255, -1)
            el_on_raw = (el_m > 0) & raw_body_bool

            raw_corners = raw_body_bool & (~el_on_raw)
            if np.any(raw_corners) and np.any(ib_bool & (~mask_bool)):
                in_med = np.median(rgb_crop[ib_bool & (~mask_bool)], axis=0)
                c_delta = np.max(
                    np.abs(rgb_crop[raw_corners].astype(np.int16) - in_med.astype(np.int16)),
                    axis=1,
                )
                if float(np.mean(c_delta > settings.INPAINT_ELLIPSE_CORNER_TOL)) >= settings.INPAINT_ELLIPSE_CORNER_MIN_MISMATCH:
                    ellipse_applied = True
                    if np.any(ib_bool & (~el_on_raw)):
                        effective_body = effective_body & (el_m > 0)

        # 2. Strip ONLY thin perimeter-connected border contour pixels touching bubble_bbox rim
        bx1 = max(0, clamped_bubble_bbox[0] - cx1)
        by1 = max(0, clamped_bubble_bbox[1] - cy1)
        bx2 = min(cw, clamped_bubble_bbox[2] - cx1)
        by2 = min(ch, clamped_bubble_bbox[3] - cy1)
        cbb_bool = np.zeros((ch, cw), dtype=bool)
        if bx2 > bx1 and by2 > by1:
            cbb_bool[by1:by2, bx1:bx2] = True

        body_unmasked = effective_body & (~mask_bool)
        if np.any(cbb_bool) and np.any(body_unmasked):
            pre_px = rgb_crop[body_unmasked]
            pre_med = np.median(pre_px, axis=0)
            pre_dom = float(
                np.mean(
                    np.max(
                        np.abs(pre_px.astype(np.int16) - pre_med.astype(np.int16)),
                        axis=1,
                    )
                    <= settings.INPAINT_UNIFORM_DOMINANT_TOL
                )
            )
            if pre_dom >= settings.INPAINT_BORDER_WALL_PRE_MIN_DOM:
                outliers = (
                    np.max(
                        np.abs(rgb_crop.astype(np.int16) - pre_med.astype(np.int16)),
                        axis=2,
                    )
                    > settings.INPAINT_BORDER_WALL_DELTA
                ) & cbb_bool & (~mask_bool)
                perim_band = cbb_bool & (~ib_bool)
                if np.any(perim_band & outliers):
                    _num_l, labels = cv2.connectedComponents(outliers.astype(np.uint8), connectivity=8)
                    perim_labels = set(np.unique(labels[perim_band & outliers])) - {0}
                    if perim_labels:
                        ext_wall = np.isin(labels, list(perim_labels))
                        ext_wall_d = cv2.dilate(ext_wall.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
                        eaten_frac = float(np.mean(ext_wall_d[body_unmasked]))
                        if eaten_frac <= settings.INPAINT_BORDER_WALL_MAX_FRACTION:
                            effective_body = effective_body & (~ext_wall_d)

    if np.any(mask_bool):
        ring_bool = (outer > 0) & (~mask_bool) & effective_body
        if np.count_nonzero(ring_bool) < 16:
            ring_bool = (outer > 0) & (~mask_bool) & ib_bool
        if np.count_nonzero(ring_bool) < 16:
            ring_bool = (outer > 0) & (~mask_bool)
        if np.count_nonzero(ring_bool) < 8:
            ring_bool = ~mask_bool
    else:
        ring_bool = (allowed_mask > 0) & effective_body
        if np.count_nonzero(ring_bool) < 8:
            ring_bool = allowed_mask > 0
        if not np.any(ring_bool):
            ring_bool = bbox_mask > 0

    n_raw = int(np.count_nonzero(raw_ring_bool))
    n_kept = int(np.count_nonzero(ring_bool & raw_ring_bool))
    ring_trimmed_ratio = round(max(0, n_raw - n_kept) / max(1, n_raw), 4)

    interior_clean = effective_body & (~mask_bool)
    eroded_clean = cv2.erode(interior_clean.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
    interior_edge_bool = ring_bool & eroded_clean
    if np.count_nonzero(interior_edge_bool) < 16:
        interior_edge_bool = ring_bool

    return ring_bool, interior_edge_bool, raw_ring_bool, ring_trimmed_ratio, ellipse_applied


def _measure_ring_statistics(
    rgb_crop: np.ndarray,
    ring_mask: np.ndarray,
    settings: Settings,
    *,
    edge_mask: Optional[np.ndarray] = None,
    raw_ring_mask: Optional[np.ndarray] = None,
    ring_trimmed_ratio: float = 0.0,
    ellipse_applied: bool = False,
    mask_bbox_ratio: float = 0.0,
    has_bubble_bbox: bool = True,
) -> RegionMetrics:
    """
    Compute BOTH raw pre-trim metrics and robust post-trim background statistics
    (median color, dominant_ratio, inlier std, MAD, trimmed fraction, interior edge density,
    and independent mask_bbox_ratio risk signal).
    """
    gray_crop = cv2.cvtColor(rgb_crop, cv2.COLOR_RGB2GRAY)
    lap = np.abs(cv2.Laplacian(gray_crop, cv2.CV_16S))
    e_mask = edge_mask if edge_mask is not None else ring_mask

    if not np.any(ring_mask):
        ring_pixels = rgb_crop.reshape(-1, 3)
        edge_density = float(np.mean(lap >= settings.INPAINT_RING_EDGE_LAPLACIAN_THRESH))
    else:
        ring_pixels = rgb_crop[ring_mask]
        if np.any(e_mask):
            edge_density = float(np.mean(lap[e_mask] >= settings.INPAINT_RING_EDGE_LAPLACIAN_THRESH))
        else:
            edge_density = float(np.mean(lap[ring_mask] >= settings.INPAINT_RING_EDGE_LAPLACIAN_THRESH))

    raw_px = rgb_crop[raw_ring_mask] if (raw_ring_mask is not None and np.any(raw_ring_mask)) else ring_pixels
    raw_px_f = raw_px.astype(np.float32)
    raw_med = np.median(raw_px, axis=0) if len(raw_px) > 0 else np.zeros((3,), dtype=np.float32)
    raw_med_i16 = np.round(raw_med).astype(np.int16)
    raw_deltas = np.max(np.abs(raw_px.astype(np.int16) - raw_med_i16), axis=1) if len(raw_px) > 0 else np.zeros((0,), dtype=np.int16)
    raw_dominant_ratio = float(np.mean(raw_deltas <= settings.INPAINT_UNIFORM_DOMINANT_TOL)) if len(raw_deltas) > 0 else 1.0
    raw_ring_std = float(np.max(np.std(raw_px_f, axis=0))) if len(raw_px_f) > 0 else 0.0

    med = np.median(ring_pixels, axis=0)
    median_color = (int(round(med[0])), int(round(med[1])), int(round(med[2])))
    median_luma = float(0.299 * median_color[0] + 0.587 * median_color[1] + 0.114 * median_color[2])

    px_f = ring_pixels.astype(np.float32)
    med_i16 = np.array(median_color, dtype=np.int16)
    deltas = np.max(np.abs(ring_pixels.astype(np.int16) - med_i16), axis=1) if len(ring_pixels) > 0 else np.zeros((0,), dtype=np.int16)
    dominant_ratio = float(np.mean(deltas <= settings.INPAINT_UNIFORM_DOMINANT_TOL)) if len(deltas) > 0 else 1.0

    raw_std_clean = float(np.max(np.std(px_f, axis=0))) if len(px_f) > 0 else 0.0
    inliers = px_f[deltas <= settings.INPAINT_UNIFORM_DOMINANT_TOL] if len(deltas) > 0 else px_f
    inlier_std = float(np.max(np.std(inliers, axis=0))) if len(inliers) > 0 else raw_std_clean
    ring_mad = float(np.max(np.median(np.abs(px_f - med.astype(np.float32)), axis=0)) * 1.4826) if len(px_f) > 0 else 0.0

    over_trimmed = ring_trimmed_ratio > settings.INPAINT_MAX_RING_TRIM_FRACTION
    max_ratio = (
        settings.INPAINT_MAX_MASK_BBOX_RATIO_BUBBLE
        if has_bubble_bbox
        else settings.INPAINT_MAX_MASK_BBOX_RATIO_NO_BUBBLE
    )
    excessive_mask_ratio = mask_bbox_ratio > max_ratio

    is_uniform = (
        not over_trimmed
        and dominant_ratio >= settings.INPAINT_UNIFORM_MIN_DOMINANT_RATIO
        and inlier_std <= settings.INPAINT_UNIFORM_MAX_STD
        and ring_mad <= settings.INPAINT_UNIFORM_MAX_MAD
        and edge_density < settings.INPAINT_COMPLEX_MIN_EDGE_DENSITY
    )
    if is_uniform:
        region_class = (
            "uniform_white" if median_luma >= settings.INPAINT_UNIFORM_WHITE_MIN_LUMA else "uniform_solid"
        )
    elif (
        over_trimmed
        or edge_density >= settings.INPAINT_COMPLEX_MIN_EDGE_DENSITY
        or ring_mad > settings.INPAINT_SIMPLE_MAX_STD
        or raw_std_clean > settings.INPAINT_SIMPLE_MAX_STD
        or dominant_ratio < settings.INPAINT_SIMPLE_MIN_DOMINANT_RATIO
    ):
        region_class = "complex_bg"
    else:
        region_class = "simple_gradient"

    return RegionMetrics(
        region_class=region_class,
        ring_std=round(inlier_std, 3),
        ring_mad=round(ring_mad, 3),
        ring_raw_std=round(raw_std_clean, 3),
        raw_ring_std=round(raw_ring_std, 3),
        raw_dominant_ratio=round(raw_dominant_ratio, 4),
        ring_trimmed_ratio=round(ring_trimmed_ratio, 4),
        ellipse_applied=ellipse_applied,
        over_trimmed=over_trimmed,
        mask_bbox_ratio=round(mask_bbox_ratio, 4),
        excessive_mask_ratio=excessive_mask_ratio,
        dominant_ratio=round(dominant_ratio, 4),
        edge_density=round(edge_density, 4),
        median_luma=round(median_luma, 2),
        median_color=median_color,
    )


def _sample_rim_pixels(
    reg_rgb: np.ndarray,
    reg_allowed: np.ndarray,
) -> np.ndarray:
    """Sample outer 2px rim inside a text_region (safe away from border) for bg estimation."""
    rh, rw = reg_rgb.shape[:2]
    rim = np.zeros((rh, rw), dtype=bool)
    band = min(2, max(1, min(rh, rw) // 4))
    rim[:band, :] = True
    rim[rh - band :, :] = True
    rim[:, :band] = True
    rim[:, rw - band :] = True
    rim = rim & (reg_allowed > 0)
    if np.count_nonzero(rim) >= 12:
        return reg_rgb[rim]
    allowed_px = reg_rgb[reg_allowed > 0]
    return allowed_px if len(allowed_px) > 0 else reg_rgb.reshape(-1, 3)


def _otsu_polarity_mask(
    reg_gray: np.ndarray,
    reg_allowed: np.ndarray,
    bg_luma: float,
) -> np.ndarray:
    """Run polarity-aware Otsu thresholding only when contrast between foreground and background is real."""
    valid_gray = reg_gray[reg_allowed > 0]
    if len(valid_gray) < 16 or int(np.ptp(valid_gray)) < 24:
        return np.zeros_like(reg_gray, dtype=np.uint8)

    candidates: List[Tuple[float, np.ndarray]] = []
    if bg_luma >= 85.0:
        t_val, _ = cv2.threshold(valid_gray, 0, 255, cv2.THRESH_BINARY_INV | cv2.THRESH_OTSU)
        mask_dark = ((reg_gray <= t_val) & (reg_allowed > 0)).astype(np.uint8) * 255
        fg = reg_gray[mask_dark > 0]
        bg = reg_gray[(reg_allowed > 0) & (mask_dark == 0)]
        if len(fg) > 0 and len(bg) > 0:
            fg_ratio = len(fg) / len(valid_gray)
            contrast = abs(float(np.mean(bg)) - float(np.mean(fg)))
            if 0.002 <= fg_ratio <= 0.65 and contrast >= 26.0:
                candidates.append((contrast, mask_dark))

    if bg_luma <= 170.0:
        t_val, _ = cv2.threshold(valid_gray, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
        mask_light = ((reg_gray >= t_val) & (reg_allowed > 0)).astype(np.uint8) * 255
        fg = reg_gray[mask_light > 0]
        bg = reg_gray[(reg_allowed > 0) & (mask_light == 0)]
        if len(fg) > 0 and len(bg) > 0:
            fg_ratio = len(fg) / len(valid_gray)
            contrast = abs(float(np.mean(fg)) - float(np.mean(bg)))
            if 0.002 <= fg_ratio <= 0.65 and contrast >= 26.0:
                candidates.append((contrast, mask_light))

    if not candidates:
        return np.zeros_like(reg_gray, dtype=np.uint8)
    candidates.sort(key=lambda item: item[0], reverse=True)
    return candidates[0][1]


def _extract_region_raw_foreground(
    reg_rgb: np.ndarray,
    reg_allowed: np.ndarray,
    settings: Settings,
    *,
    has_bubble_bbox: bool = True,
    protected_interior_mask: Optional[np.ndarray] = None,
    struct_lines_override: Optional[np.ndarray] = None,
) -> np.ndarray:
    """
    Extract raw candidate text pixels inside a single text_region without morphological opening
    so fine furigana strokes and tiny punctuation dots (ellipsis, !!, ?, ー) are preserved.
    When has_bubble_bbox=False, suppresses straight through-frame panel divider lines ONLY outside
    any protected bubble interior so long glyphs ('ー', '!!') inside a bubble are never wiped.
    """
    rh, rw = reg_rgb.shape[:2]
    if rh < 2 or rw < 2 or not np.any(reg_allowed):
        return np.zeros((rh, rw), dtype=np.uint8)

    reg_gray = cv2.cvtColor(reg_rgb, cv2.COLOR_RGB2GRAY)

    # Check quiet non-edge background vs rim so a panel border on the box edge doesn't trigger noisy thresholding
    rim_pixels = _sample_rim_pixels(reg_rgb, reg_allowed)
    bg_rgb = np.median(rim_pixels, axis=0)
    bg_luma = float(0.299 * bg_rgb[0] + 0.587 * bg_rgb[1] + 0.114 * bg_rgb[2])
    bg_std = float(np.max(np.std(rim_pixels.astype(np.float32), axis=0))) if len(rim_pixels) > 0 else 0.0

    if not has_bubble_bbox and bg_std > settings.INPAINT_UNIFORM_MAX_STD * 1.4:
        lap_reg = np.abs(cv2.Laplacian(reg_gray, cv2.CV_16S))
        quiet_mask = (reg_allowed > 0) & (lap_reg <= 18)
        if int(np.count_nonzero(quiet_mask)) >= 24:
            q_rgb, q_luma = _estimate_interior_seed_rgb(reg_rgb, quiet_mask.astype(np.uint8) * 255)
            q_pts = reg_rgb[quiet_mask]
            q_dom = float(
                np.mean(
                    np.max(np.abs(q_pts.astype(np.int16) - q_rgb.astype(np.int16)), axis=1)
                    <= settings.INPAINT_UNIFORM_DOMINANT_TOL
                )
            )
            if q_dom >= 0.72:
                bg_rgb = q_rgb.astype(np.float64)
                bg_luma = q_luma
                bg_std = float(np.max(np.std(q_pts[np.max(np.abs(q_pts.astype(np.int16) - q_rgb.astype(np.int16)), axis=1) <= 18].astype(np.float32), axis=0))) if np.any(quiet_mask) else bg_std

    otsu_mask = _otsu_polarity_mask(reg_gray, reg_allowed, bg_luma)

    if bg_std <= settings.INPAINT_UNIFORM_MAX_STD * 1.4:
        color_delta = np.max(np.abs(reg_rgb.astype(np.int16) - bg_rgb.astype(np.int16)), axis=2)
        luma_delta = np.abs(reg_gray.astype(np.float32) - bg_luma)
        diff_mask = ((color_delta >= 26) | (luma_delta >= 22)).astype(np.uint8) * 255
        cand = cv2.bitwise_or(otsu_mask, diff_mask)
    else:
        min_dim = min(rh, rw)
        ksize = min(35, max(9, (min_dim // 3) | 1))
        if ksize % 2 == 0:
            ksize = max(9, ksize - 1)
        local_bg = cv2.medianBlur(reg_gray, ksize)
        local_delta = np.abs(reg_gray.astype(np.int16) - local_bg.astype(np.int16))
        local_mask = (local_delta >= 28).astype(np.uint8) * 255
        otsu_fg_ratio = float(np.count_nonzero(otsu_mask & (reg_allowed > 0))) / max(1, int(np.count_nonzero(reg_allowed)))
        if otsu_fg_ratio <= 0.28:
            cand = cv2.bitwise_or(otsu_mask, local_mask)
        else:
            cand = local_mask
        valid_count = max(1, int(np.count_nonzero(reg_allowed)))
        if (np.count_nonzero(cand & (reg_allowed > 0)) / valid_count) > 0.65:
            cand = (local_delta >= 42).astype(np.uint8) * 255

    # When no bubble_bbox exists, suppress straight through-frame panel lines OUTSIDE protected interior
    if not has_bubble_bbox:
        struct_lines = (
            struct_lines_override.copy()
            if struct_lines_override is not None
            else _detect_structural_lines(reg_gray, protect_tall_blocks=(protected_interior_mask is None))
        )
        if struct_lines_override is not None and protected_interior_mask is None:
            struct_lines |= _detect_structural_lines(reg_gray, protect_tall_blocks=True)
        if protected_interior_mask is not None:
            struct_lines = struct_lines & (protected_interior_mask == 0)
        if np.any(struct_lines):
            cand[struct_lines] = 0

    cand = cv2.bitwise_and(cand, (reg_allowed > 0).astype(np.uint8) * 255)

    # Filter connected components: drop 1px speckles, hollow bubble-border rings, and external panel lines
    num_labels, labels, stats, _ = cv2.connectedComponentsWithStats(cand, connectivity=8)
    cleaned = np.zeros((rh, rw), dtype=np.uint8)
    min_area = max(1, settings.INPAINT_MASK_MIN_COMPONENT_AREA)

    for label_idx in range(1, num_labels):
        area = int(stats[label_idx, cv2.CC_STAT_AREA])
        if area < min_area:
            continue
        cx = int(stats[label_idx, cv2.CC_STAT_LEFT])
        cy = int(stats[label_idx, cv2.CC_STAT_TOP])
        cw_c = int(stats[label_idx, cv2.CC_STAT_WIDTH])
        ch_c = int(stats[label_idx, cv2.CC_STAT_HEIGHT])
        touches_edges = (
            int(cx <= 0)
            + int(cy <= 0)
            + int(cx + cw_c >= rw)
            + int(cy + ch_c >= rh)
        )
        fill_ratio = area / max(1, cw_c * ch_c)
        # Discard hollow framing ring touching multiple edges
        if touches_edges >= 3 and cw_c >= 0.80 * rw and ch_c >= 0.80 * rh and fill_ratio <= 0.30:
            continue
        # Discard external through-frame panel divider lines (never drop glyphs inside protected bubble interior!)
        in_protected = (
            protected_interior_mask is not None
            and float(np.mean(protected_interior_mask[labels == label_idx] > 0)) >= 0.75
        )
        if not has_bubble_bbox and not in_protected:
            if (cy <= 1 and cy + ch_c >= rh - 1 and ch_c >= max(24, int(0.85 * rh)) and cw_c <= max(8, int(0.20 * rw))):
                continue
            if (cx <= 1 and cx + cw_c >= rw - 1 and cw_c >= max(24, int(0.85 * rw)) and ch_c <= max(8, int(0.20 * rh))):
                continue
        cleaned[labels == label_idx] = 255

    return cleaned


def _measure_crop_structural_dark_pixels(
    orig_rgb: np.ndarray,
    after_rgb: np.ndarray,
    cbb_crop: Optional[Tuple[int, int, int, int]],
    bbox_crop: Tuple[int, int, int, int],
    raw_mask_crop: Optional[np.ndarray],
    settings: Settings,
    *,
    protected_interior_crop: Optional[np.ndarray] = None,
) -> Tuple[Optional[float], Optional[float], int]:
    """
    Measure objective post-inpaint preservation of dark structural strokes:
    1) Perimeter-connected bubble outline pixels inside `cbb_crop` (4-connected to outer 2..3px shell
       and strictly excluding `protected_interior_crop` + `raw_mask_crop` so interior glyphs NEVER
       count as outline loss).
    2) Straight structural panel line pixels crossing crop/bbox outside `protected_interior_crop`.
    Returns (border_preserved_ratio_or_None, panel_preserved_ratio_or_None, structural_dark_before).
    """
    ch, cw = orig_rgb.shape[:2]
    orig_gray = cv2.cvtColor(orig_rgb, cv2.COLOR_RGB2GRAY)
    after_gray = cv2.cvtColor(after_rgb, cv2.COLOR_RGB2GRAY)
    raw_bool = (raw_mask_crop > 0) if raw_mask_crop is not None else np.zeros((ch, cw), dtype=bool)
    prot_bool = (
        (protected_interior_crop > 0)
        if protected_interior_crop is not None
        else np.zeros((ch, cw), dtype=bool)
    )

    border_ratio: Optional[float] = None
    border_before = 0

    if cbb_crop is not None:
        bx1, by1, bx2, by2 = cbb_crop
        bw, bh = max(1, bx2 - bx1), max(1, by2 - by1)
        cbb_bool = np.zeros((ch, cw), dtype=bool)
        cbb_bool[by1:by2, bx1:bx2] = True
        shell_w = max(2, min(3, min(bw, bh) // 20))
        inner_core = _compute_inset_box(cbb_crop, shell_w)
        core_bool = np.zeros((ch, cw), dtype=bool)
        if inner_core[2] > inner_core[0] and inner_core[3] > inner_core[1]:
            core_bool[inner_core[1]:inner_core[3], inner_core[0]:inner_core[2]] = True

        # Estimate interior tone from protected interior if present, else center box
        tone_seed_mask = prot_bool if np.any(prot_bool) else core_bool
        _, seed_luma = _estimate_interior_seed_rgb(
            orig_rgb, tone_seed_mask.astype(np.uint8) * 255 if np.any(tone_seed_mask) else None
        )
        if seed_luma >= 120.0:
            raw_dark = cbb_bool & (orig_gray < 140)
            after_dark = after_gray < 140
        else:
            raw_dark = cbb_bool & (orig_gray > 165)
            after_dark = after_gray > 165

        # Keep ONLY perimeter-connected outline components (connectivity=4) excluding protected interior
        rim_touch = raw_dark & (~core_bool) & (~prot_bool)
        cand_outline = np.zeros((ch, cw), dtype=bool)
        if np.any(rim_touch):
            search_dark = raw_dark & (~prot_bool) & (~raw_bool)
            _nl, b_labels = cv2.connectedComponents(search_dark.astype(np.uint8), connectivity=4)
            wall_ids = set(np.unique(b_labels[rim_touch & search_dark])) - {0}
            if wall_ids:
                cand_outline = np.isin(b_labels, list(wall_ids))

        cand_outline = cand_outline & (~raw_bool) & (~prot_bool)
        border_before = int(np.count_nonzero(cand_outline))
        if border_before >= 16:
            border_after = int(np.count_nonzero(cand_outline & after_dark))
            border_ratio = round(border_after / float(border_before), 4)

    panel_lines = _detect_structural_lines(orig_gray)
    panel_mask = panel_lines & (orig_gray < 145) & (~prot_bool)
    panel_before = int(np.count_nonzero(panel_mask))
    panel_ratio: Optional[float] = None
    if panel_before >= 16:
        panel_after = int(np.count_nonzero(panel_mask & (after_gray < 145)))
        panel_ratio = round(panel_after / float(panel_before), 4)

    return border_ratio, panel_ratio, border_before


def generate_bubble_mask_and_classify(
    image: Image.Image,
    geometry: Dict[str, Any],
    settings: Settings,
    *,
    dilate_px: Optional[int] = None,
    bubble_type: Optional[str] = None,
) -> Optional[BubbleMaskAndClassification]:
    """
    Compute crop bounding box, flood-fill/enclosed protected interior, dilated safe text mask,
    background classification metrics, and high-risk flags without allocating full-page buffers.
    """
    img_w, img_h = image.size
    clamped_bbox = clamp_box_to_image(geometry["bbox"], img_w, img_h)
    if clamped_bbox is None:
        return None

    source_class = str(geometry.get("source_class") or "")
    raw_bubble_bbox = geometry.get("bubble_bbox")
    clamped_bubble_bbox = (
        clamp_box_to_image(raw_bubble_bbox, img_w, img_h)
        if raw_bubble_bbox is not None
        else None
    )

    raw_regions = geometry.get("text_regions") or [geometry["bbox"]]
    clamped_regions: List[Tuple[int, int, int, int]] = []
    for reg in raw_regions:
        cr = clamp_box_to_image(reg, img_w, img_h)
        if cr is not None:
            clamped_regions.append(cr)
    if not clamped_regions:
        clamped_regions = [clamped_bbox]

    bubble_or_speech_hint = (
        clamped_bubble_bbox is None
        and not bool(geometry.get("manual_no_bubble"))
        and (
            (bubble_type or "").lower() in ("speech", "narration")
            or source_class in ("bubble+text_bubble", "bubble_only")
        )
    )
    pad = max(
        4,
        settings.INPAINT_CROP_CONTEXT_PX,
        int(settings.INPAINT_ENCLOSED_SEARCH_MAX_PAD_PX) if bubble_or_speech_hint else 0,
    )
    cx1 = max(0, clamped_bbox[0] - pad)
    cy1 = max(0, clamped_bbox[1] - pad)
    cx2 = min(img_w, clamped_bbox[2] + pad)
    cy2 = min(img_h, clamped_bbox[3] + pad)
    if cx2 <= cx1 or cy2 <= cy1:
        return None

    crop_img = image.crop((cx1, cy1, cx2, cy2)).convert("RGB")
    try:
        rgb_crop = np.asarray(crop_img, dtype=np.uint8)
    finally:
        crop_img.close()

    ch, cw = rgb_crop.shape[:2]

    bbox_mask = np.zeros((ch, cw), dtype=np.uint8)
    bx1, by1, bx2, by2 = (
        clamped_bbox[0] - cx1,
        clamped_bbox[1] - cy1,
        clamped_bbox[2] - cx1,
        clamped_bbox[3] - cy1,
    )
    bbox_mask[by1:by2, bx1:bx2] = 255

    regions_mask = np.zeros((ch, cw), dtype=np.uint8)
    for r in clamped_regions:
        rx1 = max(0, r[0] - cx1)
        ry1 = max(0, r[1] - cy1)
        rx2 = min(cw, r[2] - cx1)
        ry2 = min(ch, r[3] - cy1)
        if rx2 > rx1 and ry2 > ry1:
            regions_mask[ry1:ry2, rx1:rx2] = 255

    interior_method = "none"
    flood_fill_failed = False
    rect_inner_mask: Optional[np.ndarray] = None
    recovered_bb_crop: Optional[Tuple[int, int, int, int]] = None
    recovered_from_center = False

    if clamped_bubble_bbox is not None:
        cbb_crop = (
            max(0, clamped_bubble_bbox[0] - cx1),
            max(0, clamped_bubble_bbox[1] - cy1),
            min(cw, clamped_bubble_bbox[2] - cx1),
            min(ch, clamped_bubble_bbox[3] - cy1),
        )
        inner_body_mask, interior_method, flood_fill_failed, rect_inner_mask = _build_flood_filled_bubble_interior(
            rgb_crop=rgb_crop,
            cbb_crop=cbb_crop,
            regions_mask=regions_mask,
            crop_box=(cx1, cy1, cx2, cy2),
            img_w=img_w,
            img_h=img_h,
            settings=settings,
        )
    else:
        enclosed = _detect_enclosed_interior_without_bubble_bbox(
            rgb_crop=rgb_crop,
            bbox_mask=bbox_mask,
            regions_mask=regions_mask,
            settings=settings,
            crop_box=(cx1, cy1, cx2, cy2),
            img_w=img_w,
            img_h=img_h,
        )
        if enclosed is not None:
            inner_body_mask = enclosed
            interior_method = "enclosed_flood"
        elif bubble_or_speech_hint:
            recovered = _recover_enclosed_interior_from_center(
                rgb_crop=rgb_crop,
                bbox_mask=bbox_mask,
                regions_mask=regions_mask,
                settings=settings,
                crop_box=(cx1, cy1, cx2, cy2),
                img_w=img_w,
                img_h=img_h,
            )
            if recovered is not None:
                inner_body_mask, recovered_bb_crop = recovered
                interior_method = "enclosed_flood"
                recovered_from_center = True
            else:
                inner_body_mask = np.full((ch, cw), 255, dtype=np.uint8)
        else:
            inner_body_mask = np.full((ch, cw), 255, dtype=np.uint8)

    has_protected_interior = interior_method in ("flood_fill", "enclosed_flood")
    effective_has_bubble = (clamped_bubble_bbox is not None) or recovered_from_center
    eff_bubble_bbox_page: Optional[Tuple[int, int, int, int]] = (
        clamped_bubble_bbox
        if clamped_bubble_bbox is not None
        else (
            (
                cx1 + recovered_bb_crop[0],
                cy1 + recovered_bb_crop[1],
                cx1 + recovered_bb_crop[2],
                cy1 + recovered_bb_crop[3],
            )
            if recovered_bb_crop is not None
            else None
        )
    )

    # For regions without bubble_bbox, detect through-frame panel lines on the padded crop_gray
    # so tight internal characters ('ー', '!!') never hit padded crop edges, while real panel
    # divider lines (and tall solid art blocks >=100px in open regions) remain locked out cleanly.
    struct_guard_mask = np.full((ch, cw), 255, dtype=np.uint8)
    crop_struct_lines: Optional[np.ndarray] = None
    if not effective_has_bubble:
        crop_gray = cv2.cvtColor(rgb_crop, cv2.COLOR_RGB2GRAY)
        crop_struct_lines = _detect_structural_lines(crop_gray)
        if not has_protected_interior:
            for r in clamped_regions:
                rx1 = max(0, r[0] - cx1)
                ry1 = max(0, r[1] - cy1)
                rx2 = min(cw, r[2] - cx1)
                ry2 = min(ch, r[3] - cy1)
                if rx2 - rx1 >= 12 and ry2 - ry1 >= 12:
                    crop_struct_lines[ry1:ry2, rx1:rx2] |= _detect_structural_lines(
                        crop_gray[ry1:ry2, rx1:rx2], protect_tall_blocks=True
                    )
        if np.any(crop_struct_lines):
            struct_guard_mask[crop_struct_lines] = 0

    allowed_mask = cv2.bitwise_and(
        cv2.bitwise_and(regions_mask, bbox_mask),
        cv2.bitwise_and(inner_body_mask, struct_guard_mask),
    )

    raw_mask = np.zeros((ch, cw), dtype=np.uint8)
    for r in clamped_regions:
        rx1 = max(0, r[0] - cx1)
        ry1 = max(0, r[1] - cy1)
        rx2 = min(cw, r[2] - cx1)
        ry2 = min(ch, r[3] - cy1)
        if rx2 - rx1 < 2 or ry2 - ry1 < 2:
            continue
        reg_allowed = allowed_mask[ry1:ry2, rx1:rx2]
        if not np.any(reg_allowed):
            continue
        reg_fg = _extract_region_raw_foreground(
            rgb_crop[ry1:ry2, rx1:rx2],
            reg_allowed,
            settings,
            has_bubble_bbox=effective_has_bubble,
            protected_interior_mask=(inner_body_mask[ry1:ry2, rx1:rx2] if has_protected_interior else None),
            struct_lines_override=(crop_struct_lines[ry1:ry2, rx1:rx2] if crop_struct_lines is not None else None),
        )
        raw_mask[ry1:ry2, rx1:rx2] = cv2.bitwise_or(raw_mask[ry1:ry2, rx1:rx2], reg_fg)

    req_dilate = settings.INPAINT_DEFAULT_DILATE_PX if dilate_px is None else max(0, int(dilate_px))
    eff_dilate = (
        req_dilate
        if effective_has_bubble
        else min(req_dilate, max(0, int(settings.INPAINT_NO_BUBBLE_MAX_DILATE_PX)))
    )

    if eff_dilate > 0 and np.any(raw_mask):
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * eff_dilate + 1, 2 * eff_dilate + 1))
        dilated = cv2.dilate(raw_mask, kernel)
    else:
        dilated = raw_mask.copy()

    final_mask = cv2.bitwise_and(dilated, allowed_mask)
    bbox_area = max(1, (bx2 - bx1) * (by2 - by1))
    eff_bb_area = (
        max(1, (eff_bubble_bbox_page[2] - eff_bubble_bbox_page[0]) * (eff_bubble_bbox_page[3] - eff_bubble_bbox_page[1]))
        if eff_bubble_bbox_page is not None
        else 0
    )
    ratio_denom = max(bbox_area, eff_bb_area)

    # Measure background statistics & raw pre-filter metrics
    ring_bool, interior_edge_bool, raw_ring_bool, ring_trimmed_ratio, ellipse_applied = (
        _build_clean_ring_and_edge_masks(
            rgb_crop=rgb_crop,
            final_mask=final_mask,
            bbox_mask=bbox_mask,
            inner_body_mask=inner_body_mask,
            allowed_mask=allowed_mask,
            clamped_bubble_bbox=eff_bubble_bbox_page,
            crop_box=(cx1, cy1, cx2, cy2),
            settings=settings,
            rect_inner_mask=rect_inner_mask,
            interior_method=interior_method,
        )
    )

    mask_bbox_ratio = float(np.count_nonzero(final_mask)) / float(ratio_denom)
    metrics = _measure_ring_statistics(
        rgb_crop,
        ring_bool,
        settings,
        edge_mask=interior_edge_bool,
        raw_ring_mask=raw_ring_bool,
        ring_trimmed_ratio=ring_trimmed_ratio,
        ellipse_applied=ellipse_applied,
        mask_bbox_ratio=mask_bbox_ratio,
        has_bubble_bbox=effective_has_bubble,
    )

    used_fallback_rect = False
    sparse_mask_complex_bg = False
    if int(np.count_nonzero(final_mask)) < 4:
        # Shrunk-rectangle fallback ONLY for uniform backgrounds AND ONLY when bubble_bbox is known
        # or ring is genuinely uniform (never wipe non-uniform/complex artwork!)
        if metrics.region_class in ("uniform_white", "uniform_solid"):
            fallback_mask = np.zeros((ch, cw), dtype=np.uint8)
            for r in clamped_regions:
                rx1 = max(0, r[0] - cx1)
                ry1 = max(0, r[1] - cy1)
                rx2 = min(cw, r[2] - cx1)
                ry2 = min(ch, r[3] - cy1)
                rw_r, rh_r = rx2 - rx1, ry2 - ry1
                if rw_r < 4 or rh_r < 4:
                    continue
                inset = max(2, int(round(min(rw_r, rh_r) * settings.INPAINT_SOLID_FALLBACK_INSET_RATIO)))
                fx1, fy1, fx2, fy2 = rx1 + inset, ry1 + inset, rx2 - inset, ry2 - inset
                if fx2 > fx1 and fy2 > fy1:
                    fallback_mask[fy1:fy2, fx1:fx2] = 255
            fallback_mask = cv2.bitwise_and(fallback_mask, allowed_mask)
            if np.any(fallback_mask):
                final_mask = fallback_mask
                used_fallback_rect = True
                mask_bbox_ratio = float(np.count_nonzero(final_mask)) / float(ratio_denom)
                metrics.mask_bbox_ratio = round(mask_bbox_ratio, 4)
                max_ratio = (
                    settings.INPAINT_MAX_MASK_BBOX_RATIO_BUBBLE
                    if effective_has_bubble
                    else settings.INPAINT_MAX_MASK_BBOX_RATIO_NO_BUBBLE
                )
                metrics.excessive_mask_ratio = mask_bbox_ratio > max_ratio
        else:
            sparse_mask_complex_bg = True

    risk_reasons: List[str] = []
    if not effective_has_bubble and metrics.region_class == "complex_bg":
        risk_reasons.append("no_bubble_complex_bg")
    if metrics.excessive_mask_ratio:
        risk_reasons.append("excessive_mask_ratio")
    if source_class == "bubble_only" and (flood_fill_failed or metrics.over_trimmed or metrics.excessive_mask_ratio):
        risk_reasons.append("bubble_only_border_risk")

    return BubbleMaskAndClassification(
        crop_box=(cx1, cy1, cx2, cy2),
        mask_crop=final_mask,
        metrics=metrics,
        used_fallback_rect=used_fallback_rect,
        sparse_mask_complex_bg=sparse_mask_complex_bg,
        interior_method=interior_method,
        flood_fill_failed=flood_fill_failed,
        raw_mask_crop=raw_mask,
        inner_body_crop=(inner_body_mask.copy() if has_protected_interior else None),
        risk_reasons=risk_reasons,
    )


def choose_method_and_quality(
    *,
    requested_method: str,
    bubble_type: str,
    metrics: RegionMetrics,
    has_mask_pixels: bool,
    sparse_mask_complex_bg: bool,
) -> Tuple[str, str, Optional[str]]:
    """
    Choose execution method ('solid_fill' | 'opencv_telea' | 'opencv_ns') and quality metadata
    ('ok' | 'needs_review'). Complex backgrounds, over-trimmed rings, and excessive mask ratios
    are flagged 'needs_review' rather than falsely marked 'ok'.
    """
    req = (requested_method or "auto").lower()

    is_complex = metrics.region_class == "complex_bg" or (
        bubble_type == "sfx" and metrics.region_class != "uniform_white" and metrics.region_class != "uniform_solid"
    )

    if sparse_mask_complex_bg or not has_mask_pixels:
        return (
            "opencv_telea" if req == "auto" else req,
            "needs_review",
            "mask_empty_complex_bg" if sparse_mask_complex_bg else "mask_empty",
        )

    over_trim_reason = "excessive_ring_trim_review" if metrics.over_trimmed else "complex_bg_review"

    if req == "auto":
        if metrics.excessive_mask_ratio and (is_complex or metrics.over_trimmed):
            return "opencv_telea", "needs_review", over_trim_reason
        if metrics.excessive_mask_ratio:
            return (
                "solid_fill" if metrics.region_class in ("uniform_white", "uniform_solid") and not is_complex else "opencv_telea",
                "needs_review",
                "excessive_mask_ratio_review",
            )
        if metrics.region_class in ("uniform_white", "uniform_solid") and not is_complex:
            return "solid_fill", "ok", None
        if metrics.region_class == "simple_gradient" and not is_complex:
            return "opencv_telea", "ok", None
        return "opencv_telea", "needs_review", over_trim_reason

    if is_complex or metrics.over_trimmed:
        return req, "needs_review", over_trim_reason
    if metrics.excessive_mask_ratio:
        return req, "needs_review", "excessive_mask_ratio_review"
    return req, "ok", None


def composite_crop_with_feather(
    orig_crop: Image.Image,
    inpainted_crop: Image.Image,
    mask_crop: np.ndarray,
    *,
    feather_px: int = 2,
    allowed_feather_bounds: Optional[np.ndarray] = None,
    raw_mask_crop: Optional[np.ndarray] = None,
) -> Tuple[Image.Image, np.ndarray]:
    """
    Blend inpainted_crop into orig_crop strictly INSIDE `mask_crop` (and within `allowed_feather_bounds`
    if provided). Feather smoothing happens strictly along the inner boundary collar of `mask_crop`
    so `changed_outside_mask == 0` byte-for-byte ALWAYS and feather can NEVER bleed outside `bbox`.
    """
    orig_arr = np.asarray(orig_crop.convert("RGB"), dtype=np.uint8)
    inp_arr = np.asarray(inpainted_crop.convert("RGB"), dtype=np.uint8)

    mask_bin = mask_crop > 0
    if allowed_feather_bounds is not None:
        mask_bin = mask_bin & (allowed_feather_bounds > 0)

    if not np.any(mask_bin):
        return orig_crop.copy(), np.zeros(mask_bin.shape, dtype=bool)

    affected = mask_bin.copy()
    eff_feather = max(0, int(feather_px))
    if eff_feather > 0:
        # Distance inward from mask boundary (~mask_bin): 1 on boundary ring, larger deeper inside
        dist_inside = cv2.distanceTransform(mask_bin.astype(np.uint8), cv2.DIST_L2, 3)
        alpha = np.where(
            mask_bin,
            np.clip(dist_inside / float(eff_feather + 0.5), 0.35, 1.0),
            0.0,
        ).astype(np.float32)
        # Keep core stroke pixels (raw_mask_crop) at alpha=1.0 so no dark glyph ghosting remains
        if raw_mask_crop is not None:
            raw_bin = (raw_mask_crop > 0) & mask_bin
            alpha[raw_bin] = 1.0
    else:
        alpha = mask_bin.astype(np.float32)

    out = orig_arr.copy()
    a_exp = alpha[affected][:, None]
    blended = np.round(
        a_exp * inp_arr[affected].astype(np.float32)
        + (1.0 - a_exp) * orig_arr[affected].astype(np.float32)
    )
    out[affected] = np.clip(blended, 0, 255).astype(np.uint8)
    return Image.fromarray(out, mode="RGB"), affected


def compute_unbiased_interior_roi(
    orig_rgb: np.ndarray,
    geometry: Dict[str, Any],
    img_w: int,
    img_h: int,
    *,
    crop_box: Optional[Tuple[int, int, int, int]] = None,
    settings: Optional[Settings] = None,
) -> np.ndarray:
    """
    Build an unbiased ground-truth interior ROI inside `geometry` (`text_regions` intersected with
    the bubble interior) WITHOUT using `final_mask` or `flood_fill` interior results, so bold
    glyphs accidentally excluded by mask flood fill are STILL counted accurately as residual text.
    - When `bubble_bbox` exists: floods exterior background inward to the outer ink contour
      (`gray < min(148, seed_luma - 36)` & `delta >= 55`, never treating bright white clouds as ink),
      takes complement (`~ext_all`) inside `bubble_bbox`, and erodes inward by 3px to exclude the
      outline ring while keeping every inner glyph. Falls back to 4px inset box if exterior leaks.
    - When `bubble_bbox` is None: takes `text_regions`, removes straight through-frame structural lines,
      and if enclosed inside a dark perimeter rim, erodes inward by 3px to exclude the enclosing outline.
    """
    arr_h, arr_w = orig_rgb.shape[:2]
    ox, oy = (crop_box[0], crop_box[1]) if crop_box is not None else (0, 0)
    orig_gray = cv2.cvtColor(orig_rgb, cv2.COLOR_RGB2GRAY)

    raw_regs = geometry.get("text_regions")
    if not raw_regs:
        fallback_reg = geometry.get("bbox") or geometry.get("bubble_bbox")
        raw_regs = [fallback_reg] if fallback_reg is not None else []
    regions_mask = np.zeros((arr_h, arr_w), dtype=bool)
    for reg in raw_regs:
        cr = clamp_box_to_image(reg, img_w, img_h)
        if cr is None:
            continue
        rx1 = max(0, cr[0] - ox)
        ry1 = max(0, cr[1] - oy)
        rx2 = min(arr_w, cr[2] - ox)
        ry2 = min(arr_h, cr[3] - oy)
        if rx2 > rx1 and ry2 > ry1:
            regions_mask[ry1:ry2, rx1:rx2] = True

    if not np.any(regions_mask):
        return regions_mask

    raw_bb = geometry.get("bubble_bbox")
    cbb = clamp_box_to_image(raw_bb, img_w, img_h) if raw_bb is not None else None
    if cbb is not None:
        bx1 = max(0, cbb[0] - ox)
        by1 = max(0, cbb[1] - oy)
        bx2 = min(arr_w, cbb[2] - ox)
        by2 = min(arr_h, cbb[3] - oy)
        bw, bh = max(1, bx2 - bx1), max(1, by2 - by1)
        if bw >= 12 and bh >= 12:
            pad = 6
            sx1, sy1 = max(0, bx1 - pad), max(0, by1 - pad)
            sx2, sy2 = min(arr_w, bx2 + pad), min(arr_h, by2 + pad)
            sub = orig_rgb[sy1:sy2, sx1:sx2]
            sub_gray = orig_gray[sy1:sy2, sx1:sx2]
            sh, sw = sub.shape[:2]
            lbx1, lby1, lbx2, lby2 = bx1 - sx1, by1 - sy1, bx2 - sx1, by2 - sy1
            c_in = _compute_inset_box((lbx1, lby1, lbx2, lby2), max(4, min(bw, bh) // 4))
            cm = np.zeros((sh, sw), dtype=np.uint8)
            if c_in[2] > c_in[0] and c_in[3] > c_in[1]:
                cm[c_in[1]:c_in[3], c_in[0]:c_in[2]] = 255
            seed_rgb, seed_luma = _estimate_interior_seed_rgb(sub, cm if np.any(cm) else None)
            chan_delta = np.max(np.abs(sub.astype(np.int16) - seed_rgb.astype(np.int16)), axis=2)
            if seed_luma >= 115.0:
                ink_wall = (sub_gray < min(148.0, seed_luma - 36.0)) & (chan_delta >= 55)
            else:
                ink_wall = (sub_gray > max(150.0, seed_luma + 42.0)) & (chan_delta >= 55)

            rim_w = max(2, min(3, min(bw, bh) // 20))
            ic = _compute_inset_box((lbx1, lby1, lbx2, lby2), rim_w)
            oshell = np.ones((sh, sw), dtype=bool)
            if ic[2] > ic[0] and ic[3] > ic[1]:
                oshell[ic[1]:ic[3], ic[0]:ic[2]] = False

            if np.any(ink_wall & oshell):
                passable = ~ink_wall
                _n, fl = cv2.connectedComponents(passable.astype(np.uint8), connectivity=4)
                ext_mask = np.zeros((sh, sw), dtype=bool)
                ext_mask[0, :] = True
                ext_mask[-1, :] = True
                ext_mask[:, 0] = True
                ext_mask[:, -1] = True
                ext_vals = set(np.unique(fl[ext_mask & passable])) - {0}
                center_vals = fl[passable & (cm > 0)]
                center_vals = center_vals[center_vals > 0]
                if len(center_vals):
                    u, c = np.unique(center_vals, return_counts=True)
                    best = int(u[int(np.argmax(c))])
                    if best not in ext_vals:
                        disk_alt = ~np.isin(fl, list(ext_vals))
                        if np.count_nonzero(disk_alt[lby1:lby2, lbx1:lbx2]) >= bw * bh * 0.20:
                            k_er = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7))
                            er = cv2.erode(disk_alt.astype(np.uint8) * 255, k_er) > 0
                            cbb_m = np.zeros((sh, sw), dtype=bool)
                            cbb_m[lby1:lby2, lbx1:lbx2] = True
                            er &= cbb_m
                            if np.any(er):
                                out_roi = np.zeros((arr_h, arr_w), dtype=bool)
                                out_roi[sy1:sy2, sx1:sx2] = er
                                return out_roi & regions_mask

        ib = _compute_inset_box((bx1, by1, bx2, by2), 4)
        out_roi = np.zeros((arr_h, arr_w), dtype=bool)
        if ib[2] > ib[0] and ib[3] > ib[1]:
            out_roi[ib[1]:ib[3], ib[0]:ib[2]] = True
        return out_roi & regions_mask

    sl = _detect_structural_lines(orig_gray)
    # If this box encloses a dark bubble outline without explicit bubble_bbox, exclude its
    # enclosing border ring (>= 3px inset from wall) so intact outlines don't skew residual text.
    raw_bb_only = geometry.get("bbox") or geometry.get("bubble_bbox")
    bb_clamped = clamp_box_to_image(raw_bb_only, img_w, img_h) if raw_bb_only is not None else None
    if bb_clamped is not None:
        bx1 = max(0, bb_clamped[0] - ox)
        by1 = max(0, bb_clamped[1] - oy)
        bx2 = min(arr_w, bb_clamped[2] - ox)
        by2 = min(arr_h, bb_clamped[3] - oy)
        if bx2 - bx1 >= 24 and by2 - by1 >= 24:
            sub_bbox = np.full((by2 - by1, bx2 - bx1), 255, dtype=np.uint8)
            sub_reg = regions_mask[by1:by2, bx1:bx2].astype(np.uint8) * 255
            enc = _detect_enclosed_interior_without_bubble_bbox(
                orig_rgb[by1:by2, bx1:bx2],
                sub_bbox,
                sub_reg,
                settings or get_settings(),
                crop_box=(ox + bx1, oy + by1, ox + bx2, oy + by2),
                img_w=img_w,
                img_h=img_h,
            )
            if enc is not None:
                enc_full = np.zeros((arr_h, arr_w), dtype=bool)
                enc_full[by1:by2, bx1:bx2] = enc > 0
                return regions_mask & enc_full & (~sl)
    return regions_mask & (~sl)


def compute_crop_residual_text(
    orig_rgb: np.ndarray,
    after_rgb: np.ndarray,
    geometry: Dict[str, Any],
    img_w: int,
    img_h: int,
    *,
    crop_box: Optional[Tuple[int, int, int, int]] = None,
    settings: Optional[Settings] = None,
) -> Tuple[int, int, float]:
    """
    Count unbiased remaining dark/high-contrast text pixels inside `geometry`'s interior ROI
    after inpainting. Returns `(residual_dark_px, residual_roi_px, residual_text_ratio)`.
    """
    roi = compute_unbiased_interior_roi(
        orig_rgb, geometry, img_w, img_h, crop_box=crop_box, settings=settings
    )
    roi_px = int(np.count_nonzero(roi))
    if roi_px <= 0:
        return 0, 0, 0.0

    orig_gray = cv2.cvtColor(orig_rgb, cv2.COLOR_RGB2GRAY)
    after_gray = cv2.cvtColor(after_rgb, cv2.COLOR_RGB2GRAY)
    _, seed_luma = _estimate_interior_seed_rgb(orig_rgb, roi.astype(np.uint8) * 255)
    if seed_luma >= 120.0:
        orig_ink = orig_gray < min(145.0, seed_luma - 45.0)
        after_ink = after_gray < min(145.0, seed_luma - 45.0)
    else:
        orig_ink = orig_gray > max(165.0, seed_luma + 45.0)
        after_ink = after_gray > max(165.0, seed_luma + 45.0)

    # Filter isolated 1px compression specks: measure connected residual text pixels >= 2px (or total orig_ink&after_ink)
    rem = orig_ink & after_ink & roi
    res_px = int(np.count_nonzero(rem))
    return res_px, roi_px, round(res_px / float(roi_px), 4)


def run_bubble_inpaint_on_crop(
    image: Image.Image,
    geometry: Dict[str, Any],
    bubble_type: str,
    provider: InpaintProvider,
    settings: Settings,
    *,
    requested_method: str = "auto",
    dilate_px: Optional[int] = None,
    skip_high_risk: bool = False,
    check_post_border_loss: bool = True,
) -> Tuple[Optional[BubbleMaskAndClassification], Optional[Image.Image], str, str, Optional[str], float]:
    """
    Full per-bubble crop workflow:
    mask (with flood-fill bubble interior & panel line protection) -> classify -> pre-risk check ->
    method select -> inpaint -> strict inward feather blend -> post-condition border/panel guard ->
    unbiased residual-text measurement.
    """
    import time

    t0 = time.perf_counter()
    analyzed = generate_bubble_mask_and_classify(
        image,
        geometry,
        settings,
        dilate_px=dilate_px,
        bubble_type=bubble_type,
    )
    if analyzed is None:
        return None, None, "skipped", "needs_review", "invalid_bbox", 0.0

    has_mask = bool(np.any(analyzed.mask_crop))
    method_used, quality_flag, reason = choose_method_and_quality(
        requested_method=requested_method,
        bubble_type=bubble_type,
        metrics=analyzed.metrics,
        has_mask_pixels=has_mask,
        sparse_mask_complex_bg=analyzed.sparse_mask_complex_bg,
    )

    cx1, cy1, cx2, cy2 = analyzed.crop_box
    crop_img = image.crop((cx1, cy1, cx2, cy2)).convert("RGB")
    orig_crop_arr = np.asarray(crop_img, dtype=np.uint8)

    if skip_high_risk and analyzed.risk_reasons:
        crop_img.close()
        analyzed.skipped_for_risk = True
        analyzed.border_preserved_ratio = 1.0
        analyzed.panel_preserved_ratio = 1.0
        res_px, roi_px, res_ratio = compute_crop_residual_text(
            orig_crop_arr, orig_crop_arr, geometry, image.width, image.height, crop_box=analyzed.crop_box
        )
        analyzed.residual_dark_px = res_px
        analyzed.residual_roi_px = roi_px
        analyzed.residual_text_ratio = res_ratio
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        return analyzed, None, "skipped_risk", "needs_review", analyzed.risk_reasons[0], round(elapsed_ms, 2)

    if not has_mask:
        crop_img.close()
        res_px, roi_px, res_ratio = compute_crop_residual_text(
            orig_crop_arr, orig_crop_arr, geometry, image.width, image.height, crop_box=analyzed.crop_box
        )
        analyzed.residual_dark_px = res_px
        analyzed.residual_roi_px = roi_px
        analyzed.residual_text_ratio = res_ratio
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        return analyzed, None, method_used, quality_flag, reason, round(elapsed_ms, 2)

    mask_img = Image.fromarray(analyzed.mask_crop, mode="L")
    try:
        raw_out = provider.inpaint(
            crop_img,
            mask_img,
            method=method_used,
            fill_color=analyzed.metrics.median_color if method_used == "solid_fill" else None,
        )
        composited_crop, _ = composite_crop_with_feather(
            crop_img,
            raw_out,
            analyzed.mask_crop,
            feather_px=settings.INPAINT_FEATHER_PX,
            allowed_feather_bounds=analyzed.mask_crop,
            raw_mask_crop=analyzed.raw_mask_crop,
        )
        raw_out.close()

        comp_crop_arr = np.asarray(composited_crop, dtype=np.uint8)

        clamped_bbox = clamp_box_to_image(geometry["bbox"], image.width, image.height)
        bbox_crop = (
            max(0, clamped_bbox[0] - cx1),
            max(0, clamped_bbox[1] - cy1),
            min(cx2 - cx1, clamped_bbox[2] - cx1),
            min(cy2 - cy1, clamped_bbox[3] - cy1),
        ) if clamped_bbox else (0, 0, cx2 - cx1, cy2 - cy1)

        raw_bb = geometry.get("bubble_bbox")
        cbb = clamp_box_to_image(raw_bb, image.width, image.height) if raw_bb is not None else None
        cbb_crop = (
            max(0, cbb[0] - cx1),
            max(0, cbb[1] - cy1),
            min(cx2 - cx1, cbb[2] - cx1),
            min(cy2 - cy1, cbb[3] - cy1),
        ) if cbb is not None else (bbox_crop if analyzed.interior_method == "enclosed_flood" else None)

        b_ratio, p_ratio, _ = _measure_crop_structural_dark_pixels(
            orig_crop_arr,
            comp_crop_arr,
            cbb_crop,
            bbox_crop,
            analyzed.raw_mask_crop,
            settings,
            protected_interior_crop=analyzed.inner_body_crop,
        )
        analyzed.border_preserved_ratio = b_ratio
        analyzed.panel_preserved_ratio = p_ratio

        border_lost = b_ratio is not None and (1.0 - b_ratio) > settings.INPAINT_POST_BORDER_LOSS_MAX_RATIO
        panel_lost = p_ratio is not None and (1.0 - p_ratio) > settings.INPAINT_POST_BORDER_LOSS_MAX_RATIO
        if check_post_border_loss and (border_lost or panel_lost):
            # Post-condition safety revert: restore original pixels for this bubble & flag needs_review
            composited_crop.close()
            analyzed.mask_crop[:] = 0
            analyzed.reverted_due_to_risk = True
            analyzed.skipped_for_risk = True
            res_px, roi_px, res_ratio = compute_crop_residual_text(
                orig_crop_arr, orig_crop_arr, geometry, image.width, image.height, crop_box=analyzed.crop_box
            )
            analyzed.residual_dark_px = res_px
            analyzed.residual_roi_px = roi_px
            analyzed.residual_text_ratio = res_ratio
            if "post_border_loss_reverted" not in analyzed.risk_reasons:
                analyzed.risk_reasons.append("post_border_loss_reverted")
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            return analyzed, None, "reverted_risk", "needs_review", "post_border_loss_reverted", round(elapsed_ms, 2)

        res_px, roi_px, res_ratio = compute_crop_residual_text(
            orig_crop_arr, comp_crop_arr, geometry, image.width, image.height, crop_box=analyzed.crop_box
        )
        analyzed.residual_dark_px = res_px
        analyzed.residual_roi_px = roi_px
        analyzed.residual_text_ratio = res_ratio
    finally:
        crop_img.close()
        mask_img.close()

    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    return analyzed, composited_crop, method_used, quality_flag, reason, round(elapsed_ms, 2)


def measure_page_structural_preservation(
    orig_rgb: np.ndarray,
    after_rgb: np.ndarray,
    mask_arr: np.ndarray,
    bubbles: Sequence[Dict[str, Any]],
    *,
    target_types: Optional[Sequence[str]] = ("speech", "narration"),
) -> Dict[str, Any]:
    """
    Compute objective page-level preservation + residual-text metrics across an original & inpainted pair:
    - changed_outside_mask: count of altered pixels where mask_arr == 0
    - panel_preserved_ratio: dark pixel survival ratio on straight panel divider lines
    - border_preserved_ratio: aggregate dark pixel survival ratio on bubble perimeters (connectivity=4)
    - residual_dark_px / residual_roi_px / residual_text_ratio: unbiased remaining text strokes in target bubbles
    """
    changed_outside_mask = int(
        np.count_nonzero(np.any(after_rgb != orig_rgb, axis=2) & (mask_arr == 0))
    )

    orig_gray = cv2.cvtColor(orig_rgb, cv2.COLOR_RGB2GRAY)
    after_gray = cv2.cvtColor(after_rgb, cv2.COLOR_RGB2GRAY)
    h, w = orig_gray.shape[:2]

    # Straight panel divider lines spanning >= 30% of full page width/height
    v_len = max(60, int(round(h * 0.30)))
    h_len = max(60, int(round(w * 0.30)))
    dark = (orig_gray < 140).astype(np.uint8) * 255
    v_lines = cv2.morphologyEx(dark, cv2.MORPH_OPEN, np.ones((v_len, 1), dtype=np.uint8)) > 0
    h_lines = cv2.morphologyEx(dark, cv2.MORPH_OPEN, np.ones((1, h_len), dtype=np.uint8)) > 0
    panel_dark = (v_lines | h_lines) & (orig_gray < 140)
    panel_before = int(np.count_nonzero(panel_dark))
    panel_after = int(np.count_nonzero(panel_dark & (after_gray < 140)))
    panel_preserved_ratio = round(panel_after / float(panel_before), 4) if panel_before > 0 else 1.0

    # Aggregate genuine bubble outline pixels connected to outer perimeter (connectivity=4, excluding text_regions)
    border_before_total = 0
    border_after_total = 0
    residual_dark_total = 0
    residual_roi_total = 0

    for item in bubbles:
        geom = item.get("geometry") if "geometry" in item else item
        if not geom:
            continue
        raw_bb = geom.get("bubble_bbox")
        if raw_bb is not None:
            cbb = clamp_box_to_image(raw_bb, w, h)
            if cbb is not None:
                bx1, by1, bx2, by2 = cbb
                bw, bh = bx2 - bx1, by2 - by1
                shell_w = max(2, min(3, min(bw, bh) // 20))
                core = _compute_inset_box(cbb, shell_w)
                patch_o = orig_rgb[by1:by2, bx1:bx2]
                patch_go = orig_gray[by1:by2, bx1:bx2]
                patch_ga = after_gray[by1:by2, bx1:bx2]
                core_mask = np.zeros((bh, bw), dtype=bool)
                if core[2] > core[0] and core[3] > core[1]:
                    core_mask[core[1] - by1 : core[3] - by1, core[0] - bx1 : core[2] - bx1] = True
                _, seed_luma = _estimate_interior_seed_rgb(patch_o, core_mask.astype(np.uint8) * 255 if np.any(core_mask) else None)
                if seed_luma >= 120.0:
                    raw_dark = patch_go < 140
                    after_match = patch_ga < 140
                else:
                    raw_dark = patch_go > 165
                    after_match = patch_ga > 165

                rim_touch = raw_dark & (~core_mask)
                ring_dark = np.zeros((bh, bw), dtype=bool)
                if np.any(rim_touch):
                    _nl, b_labels = cv2.connectedComponents(raw_dark.astype(np.uint8), connectivity=4)
                    wall_ids = set(np.unique(b_labels[rim_touch])) - {0}
                    if wall_ids:
                        ring_dark = np.isin(b_labels, list(wall_ids))

                src_cls = str(geom.get("source_class") or "")
                if src_cls != "bubble_only":
                    for treg in (geom.get("text_regions") or []):
                        ct = clamp_box_to_image(treg, w, h)
                        if ct:
                            tx1 = max(0, ct[0] - bx1)
                            ty1 = max(0, ct[1] - by1)
                            tx2 = min(bw, ct[2] - bx1)
                            ty2 = min(bh, ct[3] - by1)
                            if tx2 > tx1 and ty2 > ty1:
                                ring_dark[ty1:ty2, tx1:tx2] = False

                cnt = int(np.count_nonzero(ring_dark))
                if cnt > 0:
                    border_before_total += cnt
                    border_after_total += int(np.count_nonzero(ring_dark & after_match))

        b_type = item.get("bubble_type")
        is_ignored = bool(item.get("is_ignored", False))
        if not is_ignored and (
            target_types is None or b_type is None or b_type in target_types
        ):
            r_px, r_roi, _ = compute_crop_residual_text(orig_rgb, after_rgb, geom, w, h)
            residual_dark_total += r_px
            residual_roi_total += r_roi

    border_preserved_ratio = (
        round(border_after_total / float(border_before_total), 4)
        if border_before_total > 0
        else 1.0
    )
    residual_text_ratio = (
        round(residual_dark_total / float(residual_roi_total), 4)
        if residual_roi_total > 0
        else 0.0
    )

    return {
        "changed_outside_mask": changed_outside_mask,
        "panel_dark_before": panel_before,
        "panel_dark_after": panel_after,
        "panel_preserved_ratio": panel_preserved_ratio,
        "border_dark_before": border_before_total,
        "border_dark_after": border_after_total,
        "border_preserved_ratio": border_preserved_ratio,
        "residual_dark_px": residual_dark_total,
        "residual_roi_px": residual_roi_total,
        "residual_text_ratio": residual_text_ratio,
    }
