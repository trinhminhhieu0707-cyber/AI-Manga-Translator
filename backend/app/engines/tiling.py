"""
Vertical tiling engine for long webtoon / comic pages.

Splits tall images into overlapping vertical slices, maps tile-local boxes back
to original image pixel coordinates, and deduplicates/merges boundary boxes.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Sequence, Tuple
from PIL import Image


BBox = Tuple[float, float, float, float]


@dataclass(frozen=True)
class TileWindow:
    index: int
    x1: int
    y1: int
    x2: int
    y2: int

    @property
    def width(self) -> int:
        return self.x2 - self.x1

    @property
    def height(self) -> int:
        return self.y2 - self.y1


@dataclass
class TileDetectionItem:
    bbox: BBox
    region_type: str
    score: float
    tile_index: int
    clipped: bool
    metadata: Dict[str, Any] = field(default_factory=dict)


def compute_tile_windows(
    width: int,
    height: int,
    trigger_height: int = 2048,
    tile_height: int = 1280,
    overlap: int = 320,
) -> List[TileWindow]:
    """
    Compute overlapping vertical tile windows in original pixel coordinates.
    Returns a single full-page window if height <= trigger_height.
    """
    if width <= 0 or height <= 0:
        raise ValueError(f"Invalid image dimensions: {width}x{height}")
    if tile_height <= overlap:
        raise ValueError(f"tile_height ({tile_height}) must be greater than overlap ({overlap})")

    if height <= trigger_height or height <= tile_height:
        return [TileWindow(index=0, x1=0, y1=0, x2=width, y2=height)]

    step = tile_height - overlap
    windows: List[TileWindow] = []
    y1 = 0
    idx = 0

    while y1 < height:
        y2 = min(height, y1 + tile_height)
        if y2 == height and y2 - y1 < tile_height:
            y1 = max(0, height - tile_height)
        windows.append(TileWindow(index=idx, x1=0, y1=y1, x2=width, y2=y2))
        if y2 >= height:
            break
        y1 += step
        idx += 1

    return windows


def crop_tile_image(image: Image.Image, tile: TileWindow) -> Image.Image:
    """Crop a single tile window from an open Pillow image and ensure RGB mode."""
    if tile.x1 == 0 and tile.y1 == 0 and tile.x2 == image.width and tile.y2 == image.height:
        return image if image.mode == "RGB" else image.convert("RGB")
    cropped = image.crop((tile.x1, tile.y1, tile.x2, tile.y2))
    return cropped if cropped.mode == "RGB" else cropped.convert("RGB")


def map_tile_bbox_to_original(bbox: Sequence[float], tile: TileWindow) -> BBox:
    """Convert tile-local (x1, y1, x2, y2) into original image pixel coordinates."""
    x1, y1, x2, y2 = float(bbox[0]), float(bbox[1]), float(bbox[2]), float(bbox[3])
    return (
        x1 + tile.x1,
        y1 + tile.y1,
        x2 + tile.x1,
        y2 + tile.y1,
    )


def map_original_bbox_to_tile(bbox: Sequence[float], tile: TileWindow) -> BBox:
    """Convert original image pixel coordinates into tile-local coordinates."""
    x1, y1, x2, y2 = float(bbox[0]), float(bbox[1]), float(bbox[2]), float(bbox[3])
    return (
        x1 - tile.x1,
        y1 - tile.y1,
        x2 - tile.x1,
        y2 - tile.y1,
    )


def is_box_clipped_at_internal_boundary(
    local_bbox: Sequence[float],
    tile: TileWindow,
    full_height: int,
    margin: float = 6.0,
) -> bool:
    """
    Return True if a tile-local box touches an internal cut edge (not outer page edge).
    Boxes cut by internal seams are usually fully visible in the overlapping neighbor tile.
    """
    _, y1, _, y2 = local_bbox
    clipped_top = tile.y1 > 0 and y1 <= margin
    clipped_bottom = tile.y2 < full_height and y2 >= (tile.height - margin)
    return clipped_top or clipped_bottom


def compute_iou(a: BBox, b: BBox) -> float:
    ix1 = max(a[0], b[0])
    iy1 = max(a[1], b[1])
    ix2 = min(a[2], b[2])
    iy2 = min(a[3], b[3])
    iw = max(0.0, ix2 - ix1)
    ih = max(0.0, iy2 - iy1)
    inter = iw * ih
    if inter <= 0.0:
        return 0.0
    area_a = max(0.0, a[2] - a[0]) * max(0.0, a[3] - a[1])
    area_b = max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1])
    union = area_a + area_b - inter
    return inter / union if union > 0.0 else 0.0


def compute_containment(a: BBox, b: BBox) -> float:
    """Return intersection / min(area(a), area(b))."""
    ix1 = max(a[0], b[0])
    iy1 = max(a[1], b[1])
    ix2 = min(a[2], b[2])
    iy2 = min(a[3], b[3])
    inter = max(0.0, ix2 - ix1) * max(0.0, iy2 - iy1)
    if inter <= 0.0:
        return 0.0
    area_a = max(0.0, a[2] - a[0]) * max(0.0, a[3] - a[1])
    area_b = max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1])
    denom = min(area_a, area_b)
    return inter / denom if denom > 0.0 else 0.0


def _horizontal_overlap_ratio(a: BBox, b: BBox) -> float:
    inter_x = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    min_w = min(max(0.0, a[2] - a[0]), max(0.0, b[2] - b[0]))
    return inter_x / min_w if min_w > 0.0 else 0.0


def _union_bbox(a: BBox, b: BBox) -> BBox:
    return (min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]))


def merge_tile_detections(
    items: List[TileDetectionItem],
    iou_threshold: float = 0.45,
    containment_threshold: float = 0.70,
    clipped_containment_threshold: float = 0.55,
    boundary_x_ratio: float = 0.65,
    boundary_gap_px: float = 16.0,
) -> List[TileDetectionItem]:
    """
    Merge overlapping detections across tiles per region_type.

    Rules:
    1. Prefer complete (non-clipped) detections over boundary-clipped fragments
       when they overlap (IoU >= iou_threshold, containment >= containment_threshold,
       or clipped containment >= clipped_containment_threshold).
    2. Deduplicate remaining overlapping boxes via score-ranked NMS.
    3. Stitch rare adjacent clipped fragments across a seam if no full box covers them
       and they align strongly horizontally right along the cut.
    """
    if not items:
        return []

    by_type: Dict[str, List[TileDetectionItem]] = {}
    for item in items:
        by_type.setdefault(item.region_type, []).append(item)

    merged_all: List[TileDetectionItem] = []

    for rtype, group in by_type.items():
        # Sort so unclipped & high-score candidates lead
        ranked = sorted(
            group,
            key=lambda it: (not it.clipped, it.score),
            reverse=True,
        )

        kept: List[TileDetectionItem] = []
        for cand in ranked:
            suppressed = False
            for existing in kept:
                iou = compute_iou(cand.bbox, existing.bbox)
                cont = compute_containment(cand.bbox, existing.bbox)
                eff_cont_thresh = (
                    clipped_containment_threshold
                    if (cand.clipped and not existing.clipped)
                    else containment_threshold
                )
                if iou >= iou_threshold or cont >= eff_cont_thresh:
                    # Existing is higher priority (unclipped or higher score)
                    suppressed = True
                    break
            if not suppressed:
                kept.append(cand)

        # Stitch adjacent clipped fragments across different tiles if they form one tall bubble
        stitched: List[TileDetectionItem] = []
        used = [False] * len(kept)
        for i in range(len(kept)):
            if used[i]:
                continue
            cur = kept[i]
            used[i] = True
            if cur.clipped:
                changed = True
                while changed:
                    changed = False
                    for j in range(len(kept)):
                        if used[j] or not kept[j].clipped or kept[j].tile_index == cur.tile_index:
                            continue
                        other = kept[j]
                        v_gap = max(other.bbox[1] - cur.bbox[3], cur.bbox[1] - other.bbox[3])
                        if v_gap <= boundary_gap_px and _horizontal_overlap_ratio(cur.bbox, other.bbox) >= boundary_x_ratio:
                            cur = TileDetectionItem(
                                bbox=_union_bbox(cur.bbox, other.bbox),
                                region_type=rtype,
                                score=max(cur.score, other.score),
                                tile_index=min(cur.tile_index, other.tile_index),
                                clipped=False,
                                metadata={**cur.metadata, "stitched_from_tiles": True},
                            )
                            used[j] = True
                            changed = True
            stitched.append(cur)

        merged_all.extend(stitched)

    return merged_all
