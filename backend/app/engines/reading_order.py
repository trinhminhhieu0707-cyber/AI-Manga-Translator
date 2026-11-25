"""
Geometric reading order heuristic for Manga (RTL), Western Comic (LTR), and Webtoon.

Designed with panel_id grouping hook so future Panel Detection (post-MVP) plugs in
without rewriting row/column ordering logic.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple


BBox = Tuple[float, float, float, float]


@dataclass
class ReadingOrderNode:
    item_id: str
    bbox: BBox
    panel_id: Optional[str] = None
    existing_order: int = 0
    order_locked: bool = False


def _vertical_overlap_ratio(a: BBox, b: BBox) -> float:
    inter_y = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    min_h = min(max(1.0, a[3] - a[1]), max(1.0, b[3] - b[1]))
    return inter_y / min_h


def _horizontal_overlap_ratio(a: BBox, b: BBox) -> float:
    inter_x = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    min_w = min(max(1.0, a[2] - a[0]), max(1.0, b[2] - b[0]))
    return inter_x / min_w


def _cx(b: BBox) -> float:
    return (b[0] + b[2]) / 2.0


def _cy(b: BBox) -> float:
    return (b[1] + b[3]) / 2.0


def _order_group_geometric(
    nodes: List[ReadingOrderNode],
    reading_direction: str,
    is_webtoon: bool,
) -> List[ReadingOrderNode]:
    if len(nodes) <= 1:
        return list(nodes)

    rtl = reading_direction.lower() == "rtl"

    if is_webtoon:
        # Webtoon vertical scroll: primarily top-to-bottom (y1), tie-breaking side-by-side bubbles
        sorted_y = sorted(nodes, key=lambda n: (n.bbox[1], _cy(n.bbox)))
        bands: List[List[ReadingOrderNode]] = []
        for node in sorted_y:
            placed = False
            for band in bands:
                ref_y1 = min(b.bbox[1] for b in band)
                ref_y2 = max(b.bbox[3] for b in band)
                if _vertical_overlap_ratio(node.bbox, (0.0, ref_y1, 1.0, ref_y2)) >= 0.40:
                    band.append(node)
                    placed = True
                    break
            if not placed:
                bands.append([node])

        ordered: List[ReadingOrderNode] = []
        for band in bands:
            band.sort(key=lambda n: _cx(n.bbox), reverse=rtl)
            ordered.extend(band)
        return ordered

    # Standard manga/comic page: cluster into horizontal row bands
    sorted_by_y = sorted(nodes, key=lambda n: (n.bbox[1], _cy(n.bbox)))
    row_bands: List[List[ReadingOrderNode]] = []
    for node in sorted_by_y:
        placed = False
        for band in row_bands:
            # Check vertical overlap or close center Y against band bounding span
            band_y1 = min(b.bbox[1] for b in band)
            band_y2 = max(b.bbox[3] for b in band)
            band_cy = sum(_cy(b.bbox) for b in band) / len(band)
            min_h = min(max(1.0, node.bbox[3] - node.bbox[1]), max(1.0, band_y2 - band_y1))
            if (
                _vertical_overlap_ratio(node.bbox, (0.0, band_y1, 1.0, band_y2)) >= 0.35
                or abs(_cy(node.bbox) - band_cy) <= 0.40 * min_h
            ):
                band.append(node)
                placed = True
                break
        if not placed:
            row_bands.append([node])

    row_bands.sort(key=lambda band: min(b.bbox[1] for b in band))

    ordered = []
    for band in row_bands:
        # Cluster horizontally overlapping items into vertical sub-columns within the band
        band_sorted_x = sorted(band, key=lambda n: _cx(n.bbox), reverse=rtl)
        sub_cols: List[List[ReadingOrderNode]] = []
        for node in band_sorted_x:
            placed = False
            for col in sub_cols:
                col_x1 = min(c.bbox[0] for c in col)
                col_x2 = max(c.bbox[2] for c in col)
                if _horizontal_overlap_ratio(node.bbox, (col_x1, 0.0, col_x2, 1.0)) >= 0.50:
                    col.append(node)
                    placed = True
                    break
            if not placed:
                sub_cols.append([node])

        sub_cols.sort(
            key=lambda col: sum(_cx(c.bbox) for c in col) / len(col),
            reverse=rtl,
        )
        for col in sub_cols:
            col.sort(key=lambda n: _cy(n.bbox))
            ordered.extend(col)

    return ordered


def compute_reading_order(
    nodes: List[ReadingOrderNode],
    reading_direction: str = "rtl",
    page_width: int = 0,
    page_height: int = 0,
    preserve_locked: bool = True,
) -> Dict[str, int]:
    """
    Compute 1-based reading order mapping {item_id: reading_order}.

    - Respects panel_id grouping if panel_id is populated on nodes.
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

        # Compute bounding box per panel to order panels first
        panel_boxes: List[ReadingOrderNode] = []
        for pid, grp in panel_groups.items():
            px1 = min(g.bbox[0] for g in grp)
            py1 = min(g.bbox[1] for g in grp)
            px2 = max(g.bbox[2] for g in grp)
            py2 = max(g.bbox[3] for g in grp)
            panel_boxes.append(
                ReadingOrderNode(item_id=pid or "__no_panel__", bbox=(px1, py1, px2, py2))
            )
        ordered_panels = _order_group_geometric(panel_boxes, reading_direction, is_webtoon)
        ordered_unlocked: List[ReadingOrderNode] = []
        for pnode in ordered_panels:
            key = None if pnode.item_id == "__no_panel__" else pnode.item_id
            grp = panel_groups[key]
            unlocked_grp = [n for n in grp if not (preserve_locked and n.order_locked)]
            ordered_unlocked.extend(_order_group_geometric(unlocked_grp, reading_direction, is_webtoon=False))
    else:
        unlocked_all = [n for n in nodes if not (preserve_locked and n.order_locked)]
        ordered_unlocked = _order_group_geometric(unlocked_all, reading_direction, is_webtoon=is_webtoon)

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

