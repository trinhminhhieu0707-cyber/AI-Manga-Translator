"""
Bubble-to-text grouping and detector class mapping rules for M2a.

Handles mapping ogkalu/comic-text-and-bubble-detector classes
('bubble', 'text_bubble', 'text_free') into logical comic bubbles:
- 'bubble' + enclosed 'text_bubble'(s) -> bubble_type='speech', status='detected'
- Multiple 'text_bubble' inside one 'bubble' -> sorted in reading order
  (vertical Japanese columns: right-to-left, top-to-bottom within a column;
   horizontal lines: top-to-bottom, left-to-right within a line)
- 'text_free' -> MUST NOT default to 'speech'; mapped to bubble_type='unknown'
  with status='needs_review' for manual inspection.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple


BBox = Tuple[float, float, float, float]


@dataclass
class LogicalBubble:
    bubble_type: str  # 'speech' | 'sfx' | 'narration' | 'unknown'
    bbox: BBox  # Primary box in original image pixels
    bubble_bbox: Optional[BBox]  # Outer balloon box if available
    text_regions: List[BBox]  # Ordered sub-regions to OCR and join
    confidence: float
    status: str  # 'detected' | 'needs_review'
    orientation_hint: str  # 'vertical' | 'horizontal' | 'unknown'
    source_class: str  # 'bubble+text_bubble' | 'bubble_only' | 'text_bubble_orphan' | 'text_free'
    metadata: Dict[str, Any] = field(default_factory=dict)


def _area(b: BBox) -> float:
    return max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1])


def _intersection_area(a: BBox, b: BBox) -> float:
    ix1 = max(a[0], b[0])
    iy1 = max(a[1], b[1])
    ix2 = min(a[2], b[2])
    iy2 = min(a[3], b[3])
    return max(0.0, ix2 - ix1) * max(0.0, iy2 - iy1)


def _iou(a: BBox, b: BBox) -> float:
    inter = _intersection_area(a, b)
    if inter <= 0.0:
        return 0.0
    union = _area(a) + _area(b) - inter
    return inter / union if union > 0.0 else 0.0


def _containment_min(a: BBox, b: BBox) -> float:
    inter = _intersection_area(a, b)
    if inter <= 0.0:
        return 0.0
    denom = min(_area(a), _area(b))
    return inter / denom if denom > 0.0 else 0.0


_CROSS_DEDUP_CLASSES = frozenset({"bubble_only", "text_bubble_orphan", "text_free"})
_CROSS_DEDUP_PRIORITY = {
    "bubble+text_bubble": 4,
    "bubble_only": 3,
    "text_bubble_orphan": 2,
    "text_free": 1,
}


def _is_overlapping_duplicate(
    cand: LogicalBubble,
    existing: LogicalBubble,
    *,
    iou_threshold: float,
    containment_threshold: float,
) -> bool:
    if (
        _iou(cand.bbox, existing.bbox) >= iou_threshold
        or _containment_min(cand.bbox, existing.bbox) >= containment_threshold
    ):
        return True
    # When an uncertain text-level detection (text_free / text_bubble_orphan) duplicates
    # one of the text_regions inside a bubble+text_bubble (e.g. identical inner box),
    # suppress the duplicate even if the outer bubble bbox is much larger (low outer IoU).
    if existing.source_class == "bubble+text_bubble" and cand.source_class in (
        "text_free",
        "text_bubble_orphan",
    ):
        for tr in existing.text_regions:
            if (
                _iou(cand.bbox, tr) >= iou_threshold
                or _containment_min(cand.bbox, tr) >= containment_threshold
            ):
                return True
    return False


def deduplicate_overlapping_bubbles(
    items: Sequence[LogicalBubble],
    *,
    iou_threshold: float = 0.50,
    containment_threshold: float = 0.75,
) -> List[LogicalBubble]:
    """
    Deduplicate strongly overlapping detections across classes
    ('bubble+text_bubble' > 'bubble_only' > 'text_bubble_orphan' > 'text_free').

    Keeps higher-reliability source_class first, then higher detector confidence.
    Clean 'bubble+text_bubble' entries are never suppressed against each other,
    while lower-priority overlapping classes (e.g. a 'text_free' duplicating a
    text region inside a 'bubble+text_bubble') are suppressed.
    """
    primary_bubbles: List[Tuple[int, LogicalBubble]] = []
    passthrough: List[Tuple[int, LogicalBubble]] = []
    candidates: List[Tuple[int, LogicalBubble]] = []
    for idx, item in enumerate(items):
        if item.source_class == "bubble+text_bubble":
            primary_bubbles.append((idx, item))
        elif item.source_class in _CROSS_DEDUP_CLASSES:
            candidates.append((idx, item))
        else:
            passthrough.append((idx, item))

    if not candidates:
        return list(items)
    if len(candidates) <= 1 and not primary_bubbles:
        return list(items)

    ranked = sorted(
        candidates,
        key=lambda pair: (
            _CROSS_DEDUP_PRIORITY.get(pair[1].source_class, 0),
            pair[1].confidence,
            -pair[0],
        ),
        reverse=True,
    )

    kept: List[Tuple[int, LogicalBubble]] = []
    suppressors = [b for _, b in primary_bubbles]
    for orig_idx, cand in ranked:
        suppressed = any(
            _is_overlapping_duplicate(
                cand,
                existing,
                iou_threshold=iou_threshold,
                containment_threshold=containment_threshold,
            )
            for existing in suppressors
        )
        if not suppressed:
            kept.append((orig_idx, cand))
            suppressors.append(cand)

    merged = sorted(primary_bubbles + passthrough + kept, key=lambda pair: pair[0])
    return [item for _, item in merged]


def _union_boxes(boxes: Sequence[BBox]) -> BBox:
    return (
        min(b[0] for b in boxes),
        min(b[1] for b in boxes),
        max(b[2] for b in boxes),
        max(b[3] for b in boxes),
    )


def infer_region_orientation(boxes: Sequence[BBox], default_lang: str = "ja") -> str:
    """Infer whether text regions are predominantly vertical columns or horizontal lines."""
    if not boxes:
        return "vertical" if default_lang == "ja" else "horizontal"
    vert_votes = 0
    horiz_votes = 0
    for x1, y1, x2, y2 in boxes:
        w = max(1.0, x2 - x1)
        h = max(1.0, y2 - y1)
        if h > w * 1.15:
            vert_votes += 1
        elif w > h * 1.15:
            horiz_votes += 1
    if vert_votes > horiz_votes:
        return "vertical"
    if horiz_votes > vert_votes:
        return "horizontal"
    return "vertical" if default_lang == "ja" else "horizontal"


def sort_text_regions_within_bubble(
    regions: Sequence[BBox],
    orientation: str = "vertical",
    reading_direction: str = "rtl",
) -> List[BBox]:
    """
    Order multiple text regions belonging to a single speech bubble.

    - Vertical manga columns: columns ordered right-to-left (cx descending),
      stacked boxes within the same column ordered top-to-bottom (cy ascending).
    - Horizontal lines: lines ordered top-to-bottom (cy ascending),
      segments on the same line ordered left-to-right (or rtl if horizontal rtl).
    """
    if len(regions) <= 1:
        return list(regions)

    if orientation == "vertical":
        # Cluster into vertical columns by horizontal overlap
        sorted_by_x = sorted(regions, key=lambda b: (b[0] + b[2]) / 2.0, reverse=True)
        columns: List[List[BBox]] = []
        for box in sorted_by_x:
            bw = max(1.0, box[2] - box[0])
            placed = False
            for col in columns:
                # Compare against representative x bounds of column
                col_x1 = min(c[0] for c in col)
                col_x2 = max(c[2] for c in col)
                col_w = max(1.0, col_x2 - col_x1)
                inter_x = max(0.0, min(box[2], col_x2) - max(box[0], col_x1))
                if inter_x / min(bw, col_w) >= 0.40:
                    col.append(box)
                    placed = True
                    break
            if not placed:
                columns.append([box])

        # Sort columns right-to-left by average cx, then top-to-bottom within each column
        columns.sort(
            key=lambda col: sum((b[0] + b[2]) / 2.0 for b in col) / len(col),
            reverse=True,
        )
        ordered: List[BBox] = []
        for col in columns:
            col.sort(key=lambda b: (b[1] + b[3]) / 2.0)
            ordered.extend(col)
        return ordered

    # Horizontal text lines: cluster into rows by vertical overlap, then top-to-bottom
    sorted_by_y = sorted(regions, key=lambda b: (b[1] + b[3]) / 2.0)
    rows: List[List[BBox]] = []
    for box in sorted_by_y:
        bh = max(1.0, box[3] - box[1])
        placed = False
        for row in rows:
            row_y1 = min(r[1] for r in row)
            row_y2 = max(r[3] for r in row)
            row_h = max(1.0, row_y2 - row_y1)
            inter_y = max(0.0, min(box[3], row_y2) - max(box[1], row_y1))
            if inter_y / min(bh, row_h) >= 0.40:
                row.append(box)
                placed = True
                break
        if not placed:
            rows.append([box])

    rows.sort(key=lambda row: sum((b[1] + b[3]) / 2.0 for b in row) / len(row))
    ordered = []
    for row in rows:
        # Horizontal text within a single bubble reads left-to-right even in RTL manga
        row.sort(key=lambda b: (b[0] + b[2]) / 2.0)
        ordered.extend(row)
    return ordered


def group_detector_regions(
    detections: Sequence[Dict[str, Any]],
    reading_direction: str = "rtl",
    default_lang: str = "ja",
    containment_threshold: float = 0.45,
) -> List[LogicalBubble]:
    """
    Group raw detections ('bubble', 'text_bubble', 'text_free') into LogicalBubble entries.

    Each item in `detections` is expected to have keys:
    `bbox` (4-tuple), `region_type` (str), `score` (float).
    """
    bubbles = [d for d in detections if d["region_type"] == "bubble"]
    text_bubbles = [d for d in detections if d["region_type"] == "text_bubble"]
    text_frees = [d for d in detections if d["region_type"] == "text_free"]
    other_regions = [
        d for d in detections if d["region_type"] not in ("bubble", "text_bubble", "text_free")
    ]

    bubble_children: Dict[int, List[Dict[str, Any]]] = {i: [] for i in range(len(bubbles))}
    orphan_text_bubbles: List[Dict[str, Any]] = []

    # 1. Assign each text_bubble to its best enclosing bubble
    for tb in text_bubbles:
        tb_box: BBox = tuple(tb["bbox"])  # type: ignore[assignment]
        tb_area = _area(tb_box)
        if tb_area <= 0.0:
            continue

        best_idx: Optional[int] = None
        best_score_key = (-1.0, float("inf"))
        for idx, b in enumerate(bubbles):
            b_box: BBox = tuple(b["bbox"])  # type: ignore[assignment]
            inter = _intersection_area(tb_box, b_box)
            cont = inter / tb_area
            if cont >= containment_threshold:
                b_area = _area(b_box)
                # Highest containment first, then smallest enclosing bubble
                key = (round(cont, 4), -b_area)
                if key > best_score_key:
                    best_score_key = key
                    best_idx = idx

        if best_idx is not None:
            bubble_children[best_idx].append(tb)
        else:
            orphan_text_bubbles.append(tb)

    logical: List[LogicalBubble] = []

    # 2. Emit grouped speech bubbles
    for idx, b in enumerate(bubbles):
        b_box: BBox = tuple(b["bbox"])  # type: ignore[assignment]
        children = bubble_children[idx]
        if children:
            child_boxes: List[BBox] = [tuple(c["bbox"]) for c in children]  # type: ignore[misc]
            orientation = infer_region_orientation(child_boxes, default_lang=default_lang)
            ordered_children = sort_text_regions_within_bubble(
                child_boxes, orientation=orientation, reading_direction=reading_direction
            )
            avg_conf = (float(b["score"]) + sum(float(c["score"]) for c in children)) / (1 + len(children))
            logical.append(
                LogicalBubble(
                    bubble_type="speech",
                    bbox=b_box,
                    bubble_bbox=b_box,
                    text_regions=ordered_children,
                    confidence=avg_conf,
                    status="detected",
                    orientation_hint=orientation,
                    source_class="bubble+text_bubble",
                    metadata={"child_count": len(ordered_children)},
                )
            )
        else:
            # Bubble detected without inner text_bubble: keep with inner inset crop & needs_review
            x1, y1, x2, y2 = b_box
            pad_x = (x2 - x1) * 0.08
            pad_y = (y2 - y1) * 0.08
            inner_box = (x1 + pad_x, y1 + pad_y, max(x1 + pad_x + 1.0, x2 - pad_x), max(y1 + pad_y + 1.0, y2 - pad_y))
            orientation = infer_region_orientation([b_box], default_lang=default_lang)
            logical.append(
                LogicalBubble(
                    bubble_type="speech",
                    bbox=b_box,
                    bubble_bbox=b_box,
                    text_regions=[inner_box],
                    confidence=float(b["score"]),
                    status="needs_review",
                    orientation_hint=orientation,
                    source_class="bubble_only",
                    metadata={"child_count": 0},
                )
            )

    # 3. Orphan text_bubble outside detected bubbles
    for tb in orphan_text_bubbles:
        tb_box = tuple(tb["bbox"])  # type: ignore[assignment]
        orientation = infer_region_orientation([tb_box], default_lang=default_lang)
        logical.append(
            LogicalBubble(
                bubble_type="speech",
                bbox=tb_box,
                bubble_bbox=None,
                text_regions=[tb_box],
                confidence=float(tb["score"]),
                status="needs_review",
                orientation_hint=orientation,
                source_class="text_bubble_orphan",
            )
        )

    # 4. text_free: MUST NOT default to 'speech' -> 'unknown' + needs_review
    for tf in text_frees:
        tf_box = tuple(tf["bbox"])  # type: ignore[assignment]
        orientation = infer_region_orientation([tf_box], default_lang=default_lang)
        logical.append(
            LogicalBubble(
                bubble_type="unknown",
                bbox=tf_box,
                bubble_bbox=None,
                text_regions=[tf_box],
                confidence=float(tf["score"]),
                status="needs_review",
                orientation_hint=orientation,
                source_class="text_free",
            )
        )

    # 5. Any generic region type from custom/test-double detectors
    for ot in other_regions:
        ot_box = tuple(ot["bbox"])  # type: ignore[assignment]
        rtype = ot["region_type"]
        mapped_type = rtype if rtype in ("speech", "sfx", "narration", "unknown") else "unknown"
        orientation = infer_region_orientation([ot_box], default_lang=default_lang)
        logical.append(
            LogicalBubble(
                bubble_type=mapped_type,
                bbox=ot_box,
                bubble_bbox=ot_box if mapped_type == "speech" else None,
                text_regions=[ot_box],
                confidence=float(ot["score"]),
                status="detected" if mapped_type == "speech" else "needs_review",
                orientation_hint=orientation,
                source_class=rtype,
            )
        )

    return deduplicate_overlapping_bubbles(logical)

