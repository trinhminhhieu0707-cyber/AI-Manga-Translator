"""
Geometric reading order heuristic for Manga (RTL), Western Comic (LTR), and Webtoon.

Designed with panel_id grouping hook so future Panel Detection (post-MVP) plugs in
without rewriting row/column ordering logic.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from statistics import median
from typing import Dict, List, Optional, Tuple


BBox = Tuple[float, float, float, float]
_METADATA_CREDIT_RE = re.compile(
    r"(?:^\s*第\s*\d+\s*[話章巻]|\bchapter\s*\d+|\bvol\.?\s*\d+|https?://|©)",
    re.IGNORECASE,
)


@dataclass
class ReadingOrderNode:
    item_id: str
    bbox: BBox
    panel_id: Optional[str] = None
    existing_order: int = 0
    order_locked: bool = False
    bubble_type: str = "speech"  # 'speech' anchors row bands; 'unknown'/'sfx'/'narration' attach afterwards
    ocr_confidence: Optional[float] = None
    ocr_text: Optional[str] = None
    ocr_suspect: bool = False
    panel_bbox: Optional[BBox] = None


def _vertical_overlap_ratio(a: BBox, b: BBox) -> float:
    inter_y = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    min_h = min(max(1.0, a[3] - a[1]), max(1.0, b[3] - b[1]))
    return inter_y / min_h


def _horizontal_overlap_ratio(a: BBox, b: BBox) -> float:
    inter_x = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    min_w = min(max(1.0, a[2] - a[0]), max(1.0, b[2] - b[0]))
    return inter_x / min_w


def _width(b: BBox) -> float:
    return max(1.0, b[2] - b[0])


def _height(b: BBox) -> float:
    return max(1.0, b[3] - b[1])


def _cx(b: BBox) -> float:
    return (b[0] + b[2]) / 2.0


def _cy(b: BBox) -> float:
    return (b[1] + b[3]) / 2.0


def _band_median_metrics(band: List[ReadingOrderNode]) -> Tuple[float, float, BBox]:
    """Return (median_cy, median_height, representative_y_box) without union stretching."""
    med_cy = float(median(_cy(b.bbox) for b in band))
    med_h = max(1.0, float(median(_height(b.bbox) for b in band)))
    rep_box: BBox = (0.0, med_cy - med_h / 2.0, 1.0, med_cy + med_h / 2.0)
    return med_cy, med_h, rep_box


def _col_median_metrics(col: List[ReadingOrderNode]) -> Tuple[float, float, BBox]:
    """Return (median_cx, median_width, representative_x_box) for sub-column grouping."""
    med_cx = float(median(_cx(c.bbox) for c in col))
    med_w = max(1.0, float(median(_width(c.bbox) for c in col)))
    rep_box: BBox = (med_cx - med_w / 2.0, 0.0, med_cx + med_w / 2.0, 1.0)
    return med_cx, med_w, rep_box


def _cluster_horizontal_bands(
    items: List[ReadingOrderNode],
    *,
    overlap_thresh: float = 0.25,
    center_thresh: float = 0.40,
) -> List[List[ReadingOrderNode]]:
    """
    Group items into horizontal row bands without transitive union chaining.
    Each candidate is compared against each band's median center Y and median height.
    """
    if not items:
        return []

    sorted_items = sorted(items, key=lambda n: (_cy(n.bbox), n.bbox[1]))
    bands: List[List[ReadingOrderNode]] = []
    for node in sorted_items:
        node_h = _height(node.bbox)
        node_cy = _cy(node.bbox)
        best_band_idx = -1
        best_key = (-1.0, float("-inf"))
        for idx, band in enumerate(bands):
            med_cy, med_h, rep_box = _band_median_metrics(band)
            min_h = min(node_h, med_h)
            ov = _vertical_overlap_ratio(node.bbox, rep_box)
            dc = abs(node_cy - med_cy)
            if ov >= overlap_thresh or dc <= center_thresh * min_h:
                key = (ov, -dc)
                if key > best_key:
                    best_key = key
                    best_band_idx = idx
        if best_band_idx >= 0:
            bands[best_band_idx].append(node)
        else:
            bands.append([node])

    bands.sort(key=lambda b: _band_median_metrics(b)[0])
    return bands


def _order_band_items(band: List[ReadingOrderNode], rtl: bool) -> List[ReadingOrderNode]:
    """Order items within one horizontal band into RTL/LTR sub-columns without X chaining."""
    if len(band) <= 1:
        return list(band)

    sorted_x = sorted(band, key=lambda n: _cx(n.bbox), reverse=rtl)
    sub_cols: List[List[ReadingOrderNode]] = []
    for node in sorted_x:
        node_w = _width(node.bbox)
        node_cx = _cx(node.bbox)
        best_col_idx = -1
        best_key = (-1.0, float("-inf"))
        for idx, col in enumerate(sub_cols):
            med_cx, med_w, rep_box = _col_median_metrics(col)
            ov_x = _horizontal_overlap_ratio(node.bbox, rep_box)
            dx = abs(node_cx - med_cx)
            if ov_x >= 0.40 or dx <= 0.35 * min(node_w, med_w):
                key = (ov_x, -dx)
                if key > best_key:
                    best_key = key
                    best_col_idx = idx
        if best_col_idx >= 0:
            sub_cols[best_col_idx].append(node)
        else:
            sub_cols.append([node])

    sub_cols.sort(key=lambda col: _col_median_metrics(col)[0], reverse=rtl)
    ordered: List[ReadingOrderNode] = []
    for col in sub_cols:
        col.sort(key=lambda n: (_cy(n.bbox), n.bbox[1]))
        ordered.extend(col)
    return ordered


def _is_ultra_narrow_edge_strip(bbox: BBox, page_width: int, page_height: int) -> bool:
    """True when a tall thin vertical region hugs the outer left/right page edge."""
    if page_width <= 0:
        return False
    x1, _, x2, _ = bbox
    w = _width(bbox)
    h = _height(bbox)
    hugging_edge = (x2 <= 0.12 * page_width) or (x1 >= 0.88 * page_width)
    very_thin = (w <= 0.08 * page_width) or (x2 <= 0.09 * page_width) or (x1 >= 0.91 * page_width)
    tall_enough = (h >= 0.25 * page_height) if page_height > 0 else True
    return hugging_edge and very_thin and tall_enough and (h >= 2.5 * w)


def _is_contained_in_box(inner: BBox, outer: BBox, min_ratio: float = 0.80) -> bool:
    ix1, iy1, ix2, iy2 = inner
    ox1, oy1, ox2, oy2 = outer
    area = max(1.0, (ix2 - ix1) * (iy2 - iy1))
    inter = max(0.0, min(ix2, ox2) - max(ix1, ox1)) * max(0.0, min(iy2, oy2) - max(iy1, oy1))
    return (inter / area) >= min_ratio


def _looks_like_metadata_credit(ocr_text: Optional[str]) -> bool:
    return bool(ocr_text and _METADATA_CREDIT_RE.search(ocr_text.strip()))


def _is_tall_or_margin_outlier(
    node: ReadingOrderNode,
    *,
    page_width: int,
    page_height: int,
    anchor_band_reps: List[Tuple[float, float, BBox]],
    global_med_anchor_h: Optional[float],
    low_ocr_confidence_threshold: float = 0.88,
) -> bool:
    """
    Detect non-speech (e.g. text_free/unknown) tall vertical or margin strips
    that should be deferred to the end rather than bridging/disrupting speech bands.

    Language-agnostic safeguard: do NOT defer high-OCR interior dialogue/narration
    (ocr_confidence >= low_ocr_confidence_threshold and not ocr_suspect and not clear credit)
    unless it is an ultra-narrow page-edge strip or escapes outside its assigned panel.
    """
    x1, _, x2, _ = node.bbox
    w = _width(node.bbox)
    h = _height(node.bbox)

    ultra_narrow_edge = _is_ultra_narrow_edge_strip(node.bbox, page_width, page_height)
    geo_outlier = False
    if page_height > 0 and h >= 0.35 * page_height:
        geo_outlier = True
    elif (
        page_width > 0
        and page_height > 0
        and (x2 <= 0.12 * page_width or x1 >= 0.88 * page_width)
        and h >= 0.25 * page_height
        and h >= 2.5 * w
    ):
        geo_outlier = True
    elif global_med_anchor_h is not None and h >= 2.2 * global_med_anchor_h:
        geo_outlier = True
    elif anchor_band_reps:
        crossed_bands = sum(
            1 for _, _, rep_box in anchor_band_reps
            if _vertical_overlap_ratio(node.bbox, rep_box) >= 0.25
        )
        if crossed_bands >= 2:
            geo_outlier = True

    if not geo_outlier:
        return False

    high_ocr_ok = (
        node.ocr_confidence is not None
        and node.ocr_confidence >= low_ocr_confidence_threshold
        and not node.ocr_suspect
        and not _looks_like_metadata_credit(node.ocr_text)
    )
    if high_ocr_ok:
        if node.panel_bbox is not None:
            if _is_contained_in_box(node.bbox, node.panel_bbox) and not ultra_narrow_edge:
                return False
        elif not ultra_narrow_edge:
            return False

    return True


def _order_group_geometric(
    nodes: List[ReadingOrderNode],
    reading_direction: str,
    is_webtoon: bool,
    page_width: int = 0,
    page_height: int = 0,
    low_ocr_confidence_threshold: float = 0.88,
) -> List[ReadingOrderNode]:
    if len(nodes) <= 1:
        return list(nodes)

    rtl = reading_direction.lower() == "rtl"

    if is_webtoon:
        # Webtoon vertical scroll: separate extreme edge/tall non-speech strips,
        # cluster non-transitively top-to-bottom, tie-break side-by-side RTL/LTR
        anchors = [n for n in nodes if n.bubble_type == "speech"]
        band_pool = anchors if anchors else nodes
        non_anchors = [n for n in nodes if n.bubble_type != "speech"] if anchors else []
        bands = _cluster_horizontal_bands(band_pool, overlap_thresh=0.40, center_thresh=0.35)
        reps = [_band_median_metrics(b) for b in bands]
        med_h = float(median(_height(a.bbox) for a in anchors)) if anchors else None

        tail: List[ReadingOrderNode] = []
        extra: List[ReadingOrderNode] = []
        for u in non_anchors:
            if _is_tall_or_margin_outlier(
                u,
                page_width=page_width,
                page_height=page_height,
                anchor_band_reps=reps,
                global_med_anchor_h=med_h,
                low_ocr_confidence_threshold=low_ocr_confidence_threshold,
            ):
                tail.append(u)
            else:
                extra.append(u)

        combined = band_pool + extra
        if not combined:
            combined = list(nodes)
            tail = []
        wbands = _cluster_horizontal_bands(combined, overlap_thresh=0.40, center_thresh=0.35)
        ordered: List[ReadingOrderNode] = []
        for band in wbands:
            band.sort(key=lambda n: _cx(n.bbox), reverse=rtl)
            ordered.extend(band)
        if tail:
            tail.sort(key=lambda n: (_cy(n.bbox), -_cx(n.bbox) if rtl else _cx(n.bbox)))
            ordered.extend(tail)
        return ordered

    # Standard manga/comic page:
    # Use ONLY 'speech' bubbles as anchors to form horizontal row bands so tall/margin
    # text_free/unknown boxes can never transitively merge distinct strips.
    anchors = [n for n in nodes if n.bubble_type == "speech"]
    non_anchors = [n for n in nodes if n.bubble_type != "speech"]

    if anchors:
        anchor_bands = _cluster_horizontal_bands(anchors, overlap_thresh=0.25, center_thresh=0.40)
        band_reps = [_band_median_metrics(b) for b in anchor_bands]
        global_med_h = float(median(_height(a.bbox) for a in anchors))

        band_attached: List[List[ReadingOrderNode]] = [[] for _ in anchor_bands]
        gap_slots: List[List[ReadingOrderNode]] = [[] for _ in range(len(anchor_bands) + 1)]
        deferred_tail: List[ReadingOrderNode] = []

        for u in non_anchors:
            if _is_tall_or_margin_outlier(
                u,
                page_width=page_width,
                page_height=page_height,
                anchor_band_reps=band_reps,
                global_med_anchor_h=global_med_h,
                low_ocr_confidence_threshold=low_ocr_confidence_threshold,
            ):
                deferred_tail.append(u)
                continue

            u_cy = _cy(u.bbox)
            best_idx = -1
            best_key = (-1.0, float("-inf"))
            for idx, (med_cy, med_h, rep_box) in enumerate(band_reps):
                ov = _vertical_overlap_ratio(u.bbox, rep_box)
                dc = abs(u_cy - med_cy)
                if ov >= 0.25 or dc <= 0.40 * min(_height(u.bbox), med_h):
                    key = (ov, -dc)
                    if key > best_key:
                        best_key = key
                        best_idx = idx

            if best_idx >= 0:
                band_attached[best_idx].append(u)
            else:
                # Non-overlapping non-speech item keeps its vertical slot (header/between-strips/footer)
                slot = len(anchor_bands)
                for idx, (med_cy, _, _) in enumerate(band_reps):
                    if u_cy < med_cy:
                        slot = idx
                        break
                gap_slots[slot].append(u)

        ordered = []
        for idx, aband in enumerate(anchor_bands):
            for gb in _cluster_horizontal_bands(gap_slots[idx], overlap_thresh=0.25, center_thresh=0.40):
                ordered.extend(_order_band_items(gb, rtl=rtl))
            ordered.extend(_order_band_items(aband + band_attached[idx], rtl=rtl))

        for gb in _cluster_horizontal_bands(gap_slots[len(anchor_bands)], overlap_thresh=0.25, center_thresh=0.40):
            ordered.extend(_order_band_items(gb, rtl=rtl))

        if deferred_tail:
            for tb in _cluster_horizontal_bands(deferred_tail, overlap_thresh=0.25, center_thresh=0.40):
                ordered.extend(_order_band_items(tb, rtl=rtl))
        return ordered

    # Fallback when group has zero speech bubbles (e.g., all unknown/narration regions):
    # isolate page-tall margin outliers if normal-sized boxes exist, cluster non-transitively.
    outliers: List[ReadingOrderNode] = []
    regular: List[ReadingOrderNode] = []
    for n in nodes:
        if _is_tall_or_margin_outlier(
            n,
            page_width=page_width,
            page_height=page_height,
            anchor_band_reps=[],
            global_med_anchor_h=None,
            low_ocr_confidence_threshold=low_ocr_confidence_threshold,
        ):
            outliers.append(n)
        else:
            regular.append(n)

    if not regular:
        regular = list(nodes)
        outliers = []

    ordered = []
    for band in _cluster_horizontal_bands(regular, overlap_thresh=0.25, center_thresh=0.40):
        ordered.extend(_order_band_items(band, rtl=rtl))
    if outliers:
        for ob in _cluster_horizontal_bands(outliers, overlap_thresh=0.25, center_thresh=0.40):
            ordered.extend(_order_band_items(ob, rtl=rtl))
    return ordered


def compute_reading_order(
    nodes: List[ReadingOrderNode],
    reading_direction: str = "rtl",
    page_width: int = 0,
    page_height: int = 0,
    preserve_locked: bool = True,
    panel_order: Optional[Dict[str, int]] = None,
    low_ocr_confidence_threshold: float = 0.88,
) -> Dict[str, int]:
    """
    Compute 1-based reading order mapping {item_id: reading_order}.

    - Respects panel_id grouping if panel_id is populated on nodes.
      If panel_order ({panel_id: order}) is supplied (e.g. from recursive XY-cut),
      panels are visited in that exact tree order; otherwise panel boxes are ordered
      geometrically.
    - Respects order_locked=True when preserve_locked=True so manual ordering is not overwritten.
    """
    if not nodes:
        return {}

    is_webtoon = page_width > 0 and page_height > 0 and (page_height / page_width) >= 2.5

    # Partition by panel_id if present
    has_panels = any(n.panel_id is not None for n in nodes)
    if has_panels:
        panel_groups: Dict[Optional[str], List[ReadingOrderNode]] = {}
        for n in nodes:
            panel_groups.setdefault(n.panel_id, []).append(n)

        if panel_order:
            ordered_panel_keys = sorted(
                panel_groups.keys(),
                key=lambda pid: (
                    panel_order[pid] if pid is not None and pid in panel_order else float("inf"),
                    min(g.bbox[1] for g in panel_groups[pid]),
                ),
            )
        else:
            # Compute bounding box per panel to order panels geometrically
            panel_boxes: List[ReadingOrderNode] = []
            for pid, grp in panel_groups.items():
                px1 = min(g.bbox[0] for g in grp)
                py1 = min(g.bbox[1] for g in grp)
                px2 = max(g.bbox[2] for g in grp)
                py2 = max(g.bbox[3] for g in grp)
                panel_boxes.append(
                    ReadingOrderNode(item_id=pid or "__no_panel__", bbox=(px1, py1, px2, py2))
                )
            ordered_panels = _order_group_geometric(
                panel_boxes,
                reading_direction,
                is_webtoon,
                page_width=page_width,
                page_height=page_height,
                low_ocr_confidence_threshold=low_ocr_confidence_threshold,
            )
            ordered_panel_keys = [
                None if pnode.item_id == "__no_panel__" else pnode.item_id
                for pnode in ordered_panels
            ]

        ordered_unlocked: List[ReadingOrderNode] = []
        for key in ordered_panel_keys:
            grp = panel_groups[key]
            unlocked_grp = [n for n in grp if not (preserve_locked and n.order_locked)]
            ordered_unlocked.extend(
                _order_group_geometric(
                    unlocked_grp,
                    reading_direction,
                    is_webtoon=False,
                    page_width=page_width,
                    page_height=page_height,
                    low_ocr_confidence_threshold=low_ocr_confidence_threshold,
                )
            )
    else:
        unlocked_all = [n for n in nodes if not (preserve_locked and n.order_locked)]
        ordered_unlocked = _order_group_geometric(
            unlocked_all,
            reading_direction,
            is_webtoon=is_webtoon,
            page_width=page_width,
            page_height=page_height,
            low_ocr_confidence_threshold=low_ocr_confidence_threshold,
        )

    if not preserve_locked:
        return {n.item_id: idx for idx, n in enumerate(ordered_unlocked, start=1)}

    locked_nodes = [n for n in nodes if n.order_locked and n.existing_order >= 1]
    if not locked_nodes:
        return {n.item_id: idx for idx, n in enumerate(ordered_unlocked, start=1)}

    # Keep locked slots intact, assign remaining slots sequentially to unlocked items
    total = len(nodes)
    result: Dict[str, int] = {}
    used_positions = set()
    # Assign locked nodes first (handling potential duplicate manual numbers deterministically)
    for ln in sorted(locked_nodes, key=lambda n: (n.existing_order, n.item_id)):
        pos = min(max(1, ln.existing_order), total)
        while pos in used_positions and pos < total:
            pos += 1
        while pos in used_positions and pos > 1:
            pos -= 1
        used_positions.add(pos)
        result[ln.item_id] = pos

    free_positions = iter(pos for pos in range(1, total + 1) if pos not in used_positions)
    for un in ordered_unlocked:
        result[un.item_id] = next(free_positions)

    return result

