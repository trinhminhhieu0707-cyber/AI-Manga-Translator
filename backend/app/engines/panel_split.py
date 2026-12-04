"""
Lightweight non-AI panel splitting via recursive XY-cut on whitespace/gutters
using NumPy/OpenCV.

- Supports disabling via configuration (ENABLE_XY_CUT_PANEL_SPLIT).
- Assigns bubbles to panels via intersection ratio and preserves panel tree order.
- Always fails safe: if no clean gutters are detected, image is a tall webtoon,
  or any processing error occurs, returns used_fallback=True with a reason so
  reading order falls back cleanly to the page-level geometric heuristic.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple
import cv2
import numpy as np
from PIL import Image


BBox = Tuple[float, float, float, float]


@dataclass(frozen=True)
class PanelRegion:
    panel_id: str
    order: int  # 1-based panel reading order from XY-cut tree
    bbox: BBox


@dataclass
class PanelSplitResult:
    panels: List[PanelRegion] = field(default_factory=list)
    used_fallback: bool = False
    fallback_reason: Optional[str] = None
    confidence: str = "fallback"  # 'strict' | 'relaxed' | 'fallback'


def _find_contiguous_true_runs(mask: np.ndarray, min_len: int) -> List[Tuple[int, int]]:
    """Return list of (start, end_exclusive) runs where mask is True for >= min_len."""
    runs: List[Tuple[int, int]] = []
    n = len(mask)
    i = 0
    while i < n:
        if mask[i]:
            j = i + 1
            while j < n and mask[j]:
                j += 1
            if (j - i) >= min_len:
                runs.append((i, j))
            i = j
        else:
            i += 1
    return runs


def _split_runs_into_segments(
    runs: List[Tuple[int, int]],
    total_len: int,
    min_panel_size: int,
) -> List[Tuple[int, int]]:
    """Convert internal gutter runs into non-empty content intervals [start, end)."""
    if not runs:
        return []
    segments: List[Tuple[int, int]] = []
    cur = 0
    for g_start, g_end in runs:
        if g_start - cur >= min_panel_size:
            segments.append((cur, g_start))
        cur = g_end
    if total_len - cur >= min_panel_size:
        segments.append((cur, total_len))
    return segments


def _trim_content_bounds(
    gutter_mask: np.ndarray,
    x1: int,
    y1: int,
    x2: int,
    y2: int,
    gutter_ratio: float,
) -> Optional[Tuple[int, int, int, int]]:
    """Trim outer gutter margins from region [x1:x2, y1:y2]."""
    sub = gutter_mask[y1:y2, x1:x2]
    if sub.size == 0:
        return None
    row_non_gutter = sub.mean(axis=1) < gutter_ratio
    col_non_gutter = sub.mean(axis=0) < gutter_ratio
    ys = np.where(row_non_gutter)[0]
    xs = np.where(col_non_gutter)[0]
    if len(ys) == 0 or len(xs) == 0:
        return None
    return (
        x1 + int(xs[0]),
        y1 + int(ys[0]),
        x1 + int(xs[-1]) + 1,
        y1 + int(ys[-1]) + 1,
    )


def _max_contiguous_true_run_1d(arr: np.ndarray) -> int:
    """Return length of longest contiguous True run in a 1D boolean array."""
    best = 0
    cur = 0
    for val in arr:
        if val:
            cur += 1
            if cur > best:
                best = cur
        else:
            cur = 0
    return best


def _line_is_uniform_gutter(
    sub_mask: np.ndarray,
    sub_raw_mask: np.ndarray,
    sub_gray: np.ndarray,
    *,
    axis: int,
    gutter_ratio: float,
    max_std: float,
    sub_ignore_mask: Optional[np.ndarray] = None,
    min_non_ignored_ratio: float = 0.40,
    min_contiguous_ratio: float = 0.0,
) -> np.ndarray:
    """
    Identify rows (axis=1) or columns (axis=0) that form a uniform-color gutter:
    1) Excluding detected bubble/text bboxes (if provided), at least min_non_ignored_ratio of the
       line must sit outside bubbles, and >= gutter_ratio of those non-bubble pixels must belong
       to the dominant background polarity (prevents dark hair or white shirts from splitting),
    2) True raw background pixels outside bubbles have std <= max_std,
    3) Optionally (for relaxed gutters), longest unbroken background run >= min_contiguous_ratio.
    """
    span_len = sub_mask.shape[1] if axis == 1 else sub_mask.shape[0]
    if sub_ignore_mask is not None:
        non_ign = ~sub_ignore_mask
        non_ign_cnt = non_ign.sum(axis=axis)
        valid_den = non_ign_cnt >= max(1.0, span_len * min_non_ignored_ratio)
        safe_den = np.maximum(non_ign_cnt, 1.0)
        frac = (sub_mask & non_ign).sum(axis=axis) / safe_den
        raw_frac = (sub_raw_mask & non_ign).sum(axis=axis) / safe_den
    else:
        non_ign = None
        valid_den = np.ones(sub_mask.shape[0] if axis == 1 else sub_mask.shape[1], dtype=bool)
        frac = sub_mask.mean(axis=axis)
        raw_frac = sub_raw_mask.mean(axis=axis)

    min_raw_frac = gutter_ratio if min_contiguous_ratio > 0.0 else max(0.0, gutter_ratio - 0.03)
    candidates = valid_den & (frac >= gutter_ratio) & (raw_frac >= min_raw_frac)
    if not np.any(candidates):
        return candidates

    if max_std >= 0:
        # Never allow MORPH_CLOSE-filled dark ink pixels (or bubbles) into std calculation
        true_bg_mask = (sub_mask & sub_raw_mask & non_ign) if non_ign is not None else (sub_mask & sub_raw_mask)
        m_f = true_bg_mask.astype(np.float32)
        count = m_f.sum(axis=axis)
        g_f = sub_gray.astype(np.float32)
        sum1 = (g_f * m_f).sum(axis=axis)
        sum2 = (g_f * g_f * m_f).sum(axis=axis)
        safe_cnt = np.maximum(count, 1.0)
        mean1 = sum1 / safe_cnt
        var = np.maximum(0.0, (sum2 / safe_cnt) - (mean1 * mean1))
        inlier_std = np.sqrt(var)
        candidates = candidates & (count > 0) & (inlier_std <= max_std)

    if min_contiguous_ratio > 0.0 and np.any(candidates):
        req_run = max(1, int(round(span_len * min_contiguous_ratio)))
        for idx in np.where(candidates)[0]:
            line = sub_raw_mask[idx, :] if axis == 1 else sub_raw_mask[:, idx]
            if _max_contiguous_true_run_1d(line) < req_run:
                candidates[idx] = False

    return candidates


def _detect_background_gutter_mask(
    gray: np.ndarray,
    *,
    white_threshold: int,
    black_threshold: int,
    gutter_std_threshold: float,
    gutter_ratio: float,
) -> Tuple[str, np.ndarray, np.ndarray]:
    """
    Detect dominant page background polarity ('light' vs 'dark' vs 'none')
    and return (polarity, raw_mask, clean_mask).
    """
    h, w = gray.shape
    bh = max(2, min(16, h // 40))
    bw = max(2, min(16, w // 40))
    border = np.concatenate(
        [
            gray[:bh, :].ravel(),
            gray[max(0, h - bh):, :].ravel(),
            gray[:, :bw].ravel(),
            gray[:, max(0, w - bw):].ravel(),
        ]
    )

    light_border = float(np.mean(border >= 185))
    dark_border = float(np.mean(border <= 70))

    # Also measure interior uniform row/col candidates in case outer edges bleed artwork
    row_std = np.std(gray, axis=1)
    col_std = np.std(gray, axis=0)
    uniform_row_meds = np.median(gray[row_std <= gutter_std_threshold], axis=1) if np.any(row_std <= gutter_std_threshold) else np.array([], dtype=np.float32)
    uniform_col_meds = np.median(gray[:, col_std <= gutter_std_threshold], axis=0) if np.any(col_std <= gutter_std_threshold) else np.array([], dtype=np.float32)
    uniform_meds = np.concatenate([uniform_row_meds, uniform_col_meds])

    uniform_light_ratio = float(np.mean(uniform_meds >= 185)) if uniform_meds.size > 0 else 0.0
    uniform_dark_ratio = float(np.mean(uniform_meds <= 70)) if uniform_meds.size > 0 else 0.0

    light_score = 0.70 * light_border + 0.30 * uniform_light_ratio
    dark_score = 0.70 * dark_border + 0.30 * uniform_dark_ratio

    # Mid-tone solid fills (e.g. uniform 180 gray) intentionally match neither polarity -> fail-safe
    if max(light_score, dark_score) < 0.25:
        empty = np.zeros_like(gray, dtype=bool)
        return "none", empty, empty

    if light_score >= dark_score:
        light_samples = border[border >= 185]
        if light_samples.size == 0:
            light_samples = gray[gray >= white_threshold]
        bg_level = int(round(float(np.median(light_samples)))) if light_samples.size > 0 else 255
        tol = max(18, 255 - white_threshold + 4)
        lo = min(white_threshold, max(180, bg_level - tol))
        hi = min(255, bg_level + tol)
        raw_mask = (gray >= lo) & (gray <= hi)
        polarity = "light"
    else:
        dark_samples = border[border <= 70]
        if dark_samples.size == 0:
            dark_samples = gray[gray <= black_threshold]
        bg_level = int(round(float(np.median(dark_samples)))) if dark_samples.size > 0 else 0
        tol = max(18, black_threshold + 4)
        lo = max(0, bg_level - tol)
        hi = min(80, max(black_threshold, bg_level + tol))
        raw_mask = (gray >= lo) & (gray <= hi)
        polarity = "dark"

    kernel = np.ones((3, 3), dtype=np.uint8)
    gutter_u8 = cv2.morphologyEx(raw_mask.astype(np.uint8), cv2.MORPH_CLOSE, kernel)
    clean_mask = gutter_u8.astype(bool)

    return polarity, raw_mask, clean_mask


def _box_has_meaningful_content(
    gutter_mask: np.ndarray,
    box: Tuple[int, int, int, int],
    *,
    gutter_ratio: float,
    min_panel_size: int,
    min_content_ratio: float = 0.035,
    min_content_pixels: int = 64,
) -> bool:
    """Ensure a split region contains actual panel artwork rather than sparse empty paper."""
    trimmed = _trim_content_bounds(gutter_mask, *box, gutter_ratio=gutter_ratio)
    if trimmed is None:
        return False
    tx1, ty1, tx2, ty2 = trimmed
    if (tx2 - tx1) < min_panel_size or (ty2 - ty1) < min_panel_size:
        return False
    non_bg = ~gutter_mask[ty1:ty2, tx1:tx2]
    non_bg_pixels = int(non_bg.sum())
    if non_bg_pixels < min_content_pixels:
        return False
    return (non_bg_pixels / max(1, non_bg.size)) >= min_content_ratio


def _is_enclosed_on_both_ends(
    sub_raw_mask: np.ndarray,
    g_start: int,
    g_end: int,
    *,
    axis: int,
) -> bool:
    """
    True when BOTH outer ends of candidate cut [g_start:g_end] are sealed by dark border lines
    (indicating the cut is inside a single closed rectangular panel outline rather than a gutter).
    """
    sub_h, sub_w = sub_raw_mask.shape
    ortho_len = sub_h if axis == 0 else sub_w
    edge_band = max(4, min(12, ortho_len // 20))
    if axis == 0:
        head_min = float(sub_raw_mask[:edge_band, g_start:g_end].mean(axis=1).min())
        tail_min = float(sub_raw_mask[max(0, sub_h - edge_band):, g_start:g_end].mean(axis=1).min())
    else:
        head_min = float(sub_raw_mask[g_start:g_end, :edge_band].mean(axis=0).min())
        tail_min = float(sub_raw_mask[g_start:g_end, max(0, sub_w - edge_band):].mean(axis=0).min())
    return head_min < 0.35 and tail_min < 0.35


def _filter_valid_runs(
    runs: List[Tuple[int, int]],
    sub_raw_mask: np.ndarray,
    gutter_mask: np.ndarray,
    *,
    axis: int,
    offset_box: Tuple[int, int, int, int],
    min_panel_size: int,
    gutter_ratio: float,
    is_relaxed: bool,
) -> List[Tuple[int, int]]:
    """
    Anti-false-cut filters for gutter candidates:
    1) Reject cuts enclosed on BOTH outer strip borders (inside a single drawn panel frame).
    2) For relaxed cuts, also reject overly wide runs (large blank backgrounds inside a panel).
    3) Verify resulting sub-segments contain real artwork content on BOTH sides.
    """
    if not runs:
        return []
    ox1, oy1, ox2, oy2 = offset_box
    sub_h, sub_w = sub_raw_mask.shape
    span_axis = sub_w if axis == 0 else sub_h
    max_relaxed_w = max(9, min(36, int(round(0.06 * span_axis))))

    filtered: List[Tuple[int, int]] = []
    for g_start, g_end in runs:
        if is_relaxed and (g_end - g_start) > max_relaxed_w:
            continue
        if _is_enclosed_on_both_ends(sub_raw_mask, g_start, g_end, axis=axis):
            continue
        filtered.append((g_start, g_end))

    if not filtered:
        return []

    segs = _split_runs_into_segments(filtered, span_axis, min_panel_size=min_panel_size)
    if len(segs) < 2:
        return []

    valid_count = 0
    for s_start, s_end in segs:
        cbox = (
            (ox1 + s_start, oy1, ox1 + s_end, oy2)
            if axis == 0
            else (ox1, oy1 + s_start, ox2, oy1 + s_end)
        )
        if _box_has_meaningful_content(
            gutter_mask, cbox, gutter_ratio=gutter_ratio, min_panel_size=min_panel_size
        ):
            valid_count += 1
    return filtered if valid_count >= 2 else []


def _xy_cut_recursive(
    gutter_mask: np.ndarray,
    raw_mask: np.ndarray,
    gray: np.ndarray,
    ignore_mask: Optional[np.ndarray],
    box: Tuple[int, int, int, int],
    reading_direction: str,
    min_panel_size: int,
    min_h_gutter: int,
    min_v_gutter: int,
    gutter_ratio: float,
    gutter_std_threshold: float,
    min_non_ignored_ratio: float = 0.40,
    allow_relaxed: bool = False,
    relaxed_gutter_ratio: float = 0.93,
    relaxed_min_contiguous_ratio: float = 0.70,
    depth: int = 0,
    max_depth: int = 6,
) -> Tuple[List[Tuple[int, int, int, int]], bool]:
    x1, y1, x2, y2 = box
    trimmed = _trim_content_bounds(gutter_mask, x1, y1, x2, y2, gutter_ratio=gutter_ratio)
    if trimmed is None:
        return [], False
    tx1, ty1, tx2, ty2 = trimmed
    w = tx2 - tx1
    h = ty2 - ty1
    if w < min_panel_size or h < min_panel_size:
        return [], False
    if depth >= max_depth:
        return [(tx1, ty1, tx2, ty2)], False

    sub = gutter_mask[ty1:ty2, tx1:tx2]
    sub_raw = raw_mask[ty1:ty2, tx1:tx2]
    sub_gray = gray[ty1:ty2, tx1:tx2]
    sub_ign = ignore_mask[ty1:ty2, tx1:tx2] if ignore_mask is not None else None

    # 1. Try horizontal gutter split first (strict, then optional relaxed only if explicitly allowed)
    used_relaxed_here = False
    row_is_gutter = _line_is_uniform_gutter(
        sub,
        sub_raw,
        sub_gray,
        axis=1,
        gutter_ratio=gutter_ratio,
        max_std=gutter_std_threshold,
        sub_ignore_mask=sub_ign,
        min_non_ignored_ratio=min_non_ignored_ratio,
    )
    h_runs = _filter_valid_runs(
        _find_contiguous_true_runs(row_is_gutter, min_len=min_h_gutter),
        sub_raw,
        gutter_mask,
        axis=1,
        offset_box=(tx1, ty1, tx2, ty2),
        min_panel_size=min_panel_size,
        gutter_ratio=gutter_ratio,
        is_relaxed=False,
    )
    h_segs = _split_runs_into_segments(h_runs, h, min_panel_size=min_panel_size)
    if len(h_segs) < 2 and allow_relaxed and relaxed_gutter_ratio < gutter_ratio:
        row_relaxed = _line_is_uniform_gutter(
            sub,
            sub_raw,
            sub_gray,
            axis=1,
            gutter_ratio=relaxed_gutter_ratio,
            max_std=gutter_std_threshold,
            sub_ignore_mask=sub_ign,
            min_non_ignored_ratio=min_non_ignored_ratio,
            min_contiguous_ratio=relaxed_min_contiguous_ratio,
        )
        valid_h_runs = _filter_valid_runs(
            _find_contiguous_true_runs(row_relaxed, min_len=min_h_gutter),
            sub_raw,
            gutter_mask,
            axis=1,
            offset_box=(tx1, ty1, tx2, ty2),
            min_panel_size=min_panel_size,
            gutter_ratio=gutter_ratio,
            is_relaxed=True,
        )
        h_segs = _split_runs_into_segments(valid_h_runs, h, min_panel_size=min_panel_size)
        if len(h_segs) >= 2:
            used_relaxed_here = True

    if len(h_segs) >= 2:
        results: List[Tuple[int, int, int, int]] = []
        any_relaxed = used_relaxed_here
        for sy1, sy2 in h_segs:
            sub_boxes, sub_relaxed = _xy_cut_recursive(
                gutter_mask,
                raw_mask,
                gray,
                ignore_mask,
                (tx1, ty1 + sy1, tx2, ty1 + sy2),
                reading_direction=reading_direction,
                min_panel_size=min_panel_size,
                min_h_gutter=min_h_gutter,
                min_v_gutter=min_v_gutter,
                gutter_ratio=gutter_ratio,
                gutter_std_threshold=gutter_std_threshold,
                min_non_ignored_ratio=min_non_ignored_ratio,
                allow_relaxed=allow_relaxed,
                relaxed_gutter_ratio=relaxed_gutter_ratio,
                relaxed_min_contiguous_ratio=relaxed_min_contiguous_ratio,
                depth=depth + 1,
                max_depth=max_depth,
            )
            results.extend(sub_boxes)
            any_relaxed = any_relaxed or sub_relaxed
        return results, any_relaxed

    # 2. Try vertical gutter split (strict, then optional relaxed only if explicitly allowed)
    used_relaxed_v = False
    col_is_gutter = _line_is_uniform_gutter(
        sub,
        sub_raw,
        sub_gray,
        axis=0,
        gutter_ratio=gutter_ratio,
        max_std=gutter_std_threshold,
        sub_ignore_mask=sub_ign,
        min_non_ignored_ratio=min_non_ignored_ratio,
    )
    v_runs = _filter_valid_runs(
        _find_contiguous_true_runs(col_is_gutter, min_len=min_v_gutter),
        sub_raw,
        gutter_mask,
        axis=0,
        offset_box=(tx1, ty1, tx2, ty2),
        min_panel_size=min_panel_size,
        gutter_ratio=gutter_ratio,
        is_relaxed=False,
    )
    v_segs = _split_runs_into_segments(v_runs, w, min_panel_size=min_panel_size)
    if len(v_segs) < 2 and allow_relaxed and relaxed_gutter_ratio < gutter_ratio:
        col_relaxed = _line_is_uniform_gutter(
            sub,
            sub_raw,
            sub_gray,
            axis=0,
            gutter_ratio=relaxed_gutter_ratio,
            max_std=gutter_std_threshold,
            sub_ignore_mask=sub_ign,
            min_non_ignored_ratio=min_non_ignored_ratio,
            min_contiguous_ratio=relaxed_min_contiguous_ratio,
        )
        valid_v_runs = _filter_valid_runs(
            _find_contiguous_true_runs(col_relaxed, min_len=min_v_gutter),
            sub_raw,
            gutter_mask,
            axis=0,
            offset_box=(tx1, ty1, tx2, ty2),
            min_panel_size=min_panel_size,
            gutter_ratio=gutter_ratio,
            is_relaxed=True,
        )
        v_segs = _split_runs_into_segments(valid_v_runs, w, min_panel_size=min_panel_size)
        if len(v_segs) >= 2:
            used_relaxed_v = True

    if len(v_segs) >= 2:
        # RTL manga reads right-to-left; LTR comic reads left-to-right
        if reading_direction.lower() == "rtl":
            v_segs = list(reversed(v_segs))
        results = []
        any_relaxed = used_relaxed_v
        for sx1, sx2 in v_segs:
            sub_boxes, sub_relaxed = _xy_cut_recursive(
                gutter_mask,
                raw_mask,
                gray,
                ignore_mask,
                (tx1 + sx1, ty1, tx1 + sx2, ty2),
                reading_direction=reading_direction,
                min_panel_size=min_panel_size,
                min_h_gutter=min_h_gutter,
                min_v_gutter=min_v_gutter,
                gutter_ratio=gutter_ratio,
                gutter_std_threshold=gutter_std_threshold,
                min_non_ignored_ratio=min_non_ignored_ratio,
                allow_relaxed=allow_relaxed,
                relaxed_gutter_ratio=relaxed_gutter_ratio,
                relaxed_min_contiguous_ratio=relaxed_min_contiguous_ratio,
                depth=depth + 1,
                max_depth=max_depth,
            )
            results.extend(sub_boxes)
            any_relaxed = any_relaxed or sub_relaxed
        return results, any_relaxed

    return [(tx1, ty1, tx2, ty2)], False


def _compute_relative_min_gutter(
    axis_dim: int,
    max_px_cap: int,
    ratio: float,
    floor_px: int,
) -> int:
    if ratio <= 0.0:
        return max(floor_px, max_px_cap)
    rel = int(round(axis_dim * ratio))
    effective_cap = max(floor_px, max_px_cap)
    return max(floor_px, min(effective_cap, rel))


def _build_ignore_mask(
    ignore_bboxes: Optional[Sequence[BBox]],
    *,
    orig_w: int,
    orig_h: int,
    work_w: int,
    work_h: int,
    scale: float,
) -> Optional[np.ndarray]:
    if not ignore_bboxes:
        return None
    page_area = float(max(1, orig_w * orig_h))
    mask = np.zeros((work_h, work_w), dtype=bool)
    any_box = False
    for bx1, by1, bx2, by2 in ignore_bboxes:
        if bx2 <= bx1 or by2 <= by1:
            continue
        # Guard against a bogus full-page detection masking out the whole image
        if ((bx2 - bx1) * (by2 - by1)) >= 0.50 * page_area:
            continue
        ix1 = max(0, int(np.floor(bx1 * scale)))
        iy1 = max(0, int(np.floor(by1 * scale)))
        ix2 = min(work_w, int(np.ceil(bx2 * scale)))
        iy2 = min(work_h, int(np.ceil(by2 * scale)))
        if ix2 > ix1 and iy2 > iy1:
            mask[iy1:iy2, ix1:ix2] = True
            any_box = True
    return mask if any_box else None


def split_panels_xy_cut(
    image: Image.Image,
    *,
    reading_direction: str = "rtl",
    enabled: bool = True,
    ignore_bboxes: Optional[Sequence[BBox]] = None,
    min_non_ignored_ratio: float = 0.40,
    min_panel_size: int = 80,
    min_gutter_width: int = 8,
    min_gutter_width_ratio: float = 0.005,
    min_gutter_floor_px: int = 3,
    white_threshold: int = 240,
    black_threshold: int = 25,
    gutter_std_threshold: float = 14.0,
    gutter_ratio: float = 0.96,
    allow_relaxed: bool = False,
    relaxed_gutter_ratio: float = 0.93,
    relaxed_min_contiguous_ratio: float = 0.70,
    max_panels: int = 24,
) -> PanelSplitResult:
    """
    Split a comic page into panels in reading order using recursive XY-cut on uniform gutters.

    Supports excluding detected bubble/text bboxes from gutter line ratios so strict (>= 0.96)
    cuts cleanly handle narrow gutters bridged by speech bubbles without false-splitting hair/art.
    Reports confidence: 'strict' | 'relaxed' | 'fallback'.
    """
    if not enabled:
        return PanelSplitResult(panels=[], used_fallback=True, fallback_reason="disabled_by_config", confidence="fallback")

    w, h = image.size
    if w <= 0 or h <= 0:
        return PanelSplitResult(panels=[], used_fallback=True, fallback_reason="invalid_dimensions", confidence="fallback")

    if (h / max(1, w)) >= 2.5:
        return PanelSplitResult(panels=[], used_fallback=True, fallback_reason="webtoon_single_column", confidence="fallback")

    try:
        # Downscale large pages slightly for fast CPU XY-cut while keeping coordinates exact
        scale = 1.0
        max_dim = max(w, h)
        if max_dim > 1600:
            scale = 1600.0 / max_dim
            sw = max(1, int(round(w * scale)))
            sh = max(1, int(round(h * scale)))
            work_img = image.convert("L").resize((sw, sh), Image.Resampling.BILINEAR)
        else:
            work_img = image.convert("L")

        gray = np.asarray(work_img, dtype=np.uint8)
        if work_img is not image:
            work_img.close()

        polarity, raw_gutter, clean_gutter = _detect_background_gutter_mask(
            gray,
            white_threshold=white_threshold,
            black_threshold=black_threshold,
            gutter_std_threshold=gutter_std_threshold,
            gutter_ratio=gutter_ratio,
        )
        if polarity == "none":
            return PanelSplitResult(
                panels=[],
                used_fallback=True,
                fallback_reason="no_clean_gutters_found",
                confidence="fallback",
            )

        scaled_min_panel = max(24, int(round(min_panel_size * scale)))
        scaled_max_gutter = max(min_gutter_floor_px, int(round(min_gutter_width * scale)))
        work_h, work_w = gray.shape
        ignore_mask = _build_ignore_mask(
            ignore_bboxes,
            orig_w=w,
            orig_h=h,
            work_w=work_w,
            work_h=work_h,
            scale=scale,
        )
        min_h_gutter = _compute_relative_min_gutter(
            work_h, scaled_max_gutter, min_gutter_width_ratio, min_gutter_floor_px
        )
        min_v_gutter = _compute_relative_min_gutter(
            work_w, scaled_max_gutter, min_gutter_width_ratio, min_gutter_floor_px
        )

        raw_boxes, any_relaxed = _xy_cut_recursive(
            clean_gutter,
            raw_gutter,
            gray,
            ignore_mask,
            (0, 0, work_w, work_h),
            reading_direction=reading_direction,
            min_panel_size=scaled_min_panel,
            min_h_gutter=min_h_gutter,
            min_v_gutter=min_v_gutter,
            gutter_ratio=gutter_ratio,
            gutter_std_threshold=gutter_std_threshold,
            min_non_ignored_ratio=min_non_ignored_ratio,
            allow_relaxed=allow_relaxed,
            relaxed_gutter_ratio=relaxed_gutter_ratio,
            relaxed_min_contiguous_ratio=relaxed_min_contiguous_ratio,
        )
    except Exception as exc:
        return PanelSplitResult(
            panels=[],
            used_fallback=True,
            fallback_reason=f"xy_cut_error:{type(exc).__name__}",
            confidence="fallback",
        )

    if len(raw_boxes) < 2:
        return PanelSplitResult(
            panels=[],
            used_fallback=True,
            fallback_reason="no_clean_gutters_found",
            confidence="fallback",
        )

    if len(raw_boxes) > max_panels:
        return PanelSplitResult(
            panels=[],
            used_fallback=True,
            fallback_reason=f"over_fragmented:{len(raw_boxes)}_regions",
            confidence="fallback",
        )

    panels: List[PanelRegion] = []
    inv_scale = 1.0 / scale
    for idx, (px1, py1, px2, py2) in enumerate(raw_boxes, start=1):
        ox1 = round(max(0.0, px1 * inv_scale), 1)
        oy1 = round(max(0.0, py1 * inv_scale), 1)
        ox2 = round(min(float(w), px2 * inv_scale), 1)
        oy2 = round(min(float(h), py2 * inv_scale), 1)
        panels.append(
            PanelRegion(
                panel_id=f"panel_{idx:03d}",
                order=idx,
                bbox=(ox1, oy1, ox2, oy2),
            )
        )

    return PanelSplitResult(
        panels=panels,
        used_fallback=False,
        fallback_reason=None,
        confidence="relaxed" if any_relaxed else "strict",
    )


def assign_bubbles_to_panels(
    bubble_bboxes: Sequence[BBox],
    panels: Sequence[PanelRegion],
    min_overlap_ratio: float = 0.25,
) -> List[Optional[PanelRegion]]:
    """
    Match each bubble bbox to the PanelRegion containing the largest fraction
    of the bubble area (falling back to nearest panel center if overlapping gutter),
    then adjust cross-panel sibling bridge bubbles situated below an upper bubble
    in the next sibling panel so strip-wide reading flow stays intact.
    """
    if not panels:
        return [None] * len(bubble_bboxes)

    assigned: List[Optional[PanelRegion]] = []
    ratios_per_bubble: List[Dict[str, float]] = []

    for bx1, by1, bx2, by2 in bubble_bboxes:
        b_area = max(1.0, (bx2 - bx1) * (by2 - by1))
        bcx = (bx1 + bx2) / 2.0
        bcy = (by1 + by2) / 2.0

        best_panel: Optional[PanelRegion] = None
        best_ratio = 0.0
        pr_map: Dict[str, float] = {}
        for p in panels:
            px1, py1, px2, py2 = p.bbox
            ix1 = max(bx1, px1)
            iy1 = max(by1, py1)
            ix2 = min(bx2, px2)
            iy2 = min(by2, py2)
            inter = max(0.0, ix2 - ix1) * max(0.0, iy2 - iy1)
            ratio = inter / b_area
            pr_map[p.panel_id] = ratio
            if ratio > best_ratio:
                best_ratio = ratio
                best_panel = p

        ratios_per_bubble.append(pr_map)
        if best_panel is not None and best_ratio >= min_overlap_ratio:
            assigned.append(best_panel)
            continue

        # Fallback: nearest panel (distance from bubble center to panel bbox)
        nearest: Optional[PanelRegion] = None
        best_dist = float("inf")
        for p in panels:
            px1, py1, px2, py2 = p.bbox
            dx = max(px1 - bcx, 0.0, bcx - px2)
            dy = max(py1 - bcy, 0.0, bcy - py2)
            dist = dx * dx + dy * dy
            if dist < best_dist:
                best_dist = dist
                nearest = p
        assigned.append(nearest)

    # Second pass: resolve cross-gutter sibling bridges
    # When a bubble genuinely straddles two horizontally-adjacent sibling panels
    # (>= 0.20 in next sibling and < 0.80 in primary) AND lies strictly below an
    # earlier bubble already inside that later sibling, attribute it to the later sibling.
    panel_by_id = {p.panel_id: p for p in panels}
    for idx, bbox in enumerate(bubble_bboxes):
        cur = assigned[idx]
        if cur is None:
            continue
        cur_ratios = ratios_per_bubble[idx]
        if cur_ratios.get(cur.panel_id, 0.0) >= 0.80:
            continue
        cy1 = cur.bbox[1]
        cy2 = cur.bbox[3]
        ch = max(1.0, cy2 - cy1)

        best_target: Optional[PanelRegion] = None
        for pid, r_other in cur_ratios.items():
            if pid == cur.panel_id or r_other < 0.20:
                continue
            cand_p = panel_by_id[pid]
            if cand_p.order <= cur.order:
                continue
            v_inter = max(0.0, min(cy2, cand_p.bbox[3]) - max(cy1, cand_p.bbox[1]))
            v_ratio = v_inter / min(ch, max(1.0, cand_p.bbox[3] - cand_p.bbox[1]))
            if v_ratio < 0.70:
                continue
            has_upper_in_cand = any(
                assigned[j] is not None
                and assigned[j].panel_id == cand_p.panel_id  # type: ignore[union-attr]
                and j != idx
                and ((bubble_bboxes[j][1] + bubble_bboxes[j][3]) / 2.0) < bbox[1]
                for j in range(len(bubble_bboxes))
            )
            has_lower_in_cur = any(
                assigned[j] is not None
                and assigned[j].panel_id == cur.panel_id  # type: ignore[union-attr]
                and j != idx
                and ((bubble_bboxes[j][1] + bubble_bboxes[j][3]) / 2.0) > bbox[3]
                for j in range(len(bubble_bboxes))
            )
            if has_upper_in_cand and not has_lower_in_cur:
                if best_target is None or cand_p.order < best_target.order:
                    best_target = cand_p
        if best_target is not None:
            assigned[idx] = best_target

    return assigned

