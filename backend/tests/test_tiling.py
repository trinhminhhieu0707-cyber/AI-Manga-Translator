import pytest

from app.engines.tiling import (
    TileDetectionItem,
    TileWindow,
    compute_tile_windows,
    is_box_clipped_at_internal_boundary,
    map_original_bbox_to_tile,
    map_tile_bbox_to_original,
    merge_tile_detections,
)


def test_short_image_produces_single_tile():
    tiles = compute_tile_windows(800, 1400, trigger_height=2048, tile_height=1280, overlap=320)
    assert len(tiles) == 1
    assert tiles[0] == TileWindow(index=0, x1=0, y1=0, x2=800, y2=1400)


def test_tall_webtoon_tile_windows_cover_full_height_with_overlap():
    tiles = compute_tile_windows(800, 10500, trigger_height=2048, tile_height=1280, overlap=320)
    assert len(tiles) >= 10
    assert tiles[0].y1 == 0
    assert tiles[-1].y2 == 10500
    for i in range(1, len(tiles)):
        # Consecutive tiles must overlap by at least 320 px (last tile may overlap more)
        overlap = tiles[i - 1].y2 - tiles[i].y1
        assert overlap >= 320


def test_tile_coordinate_round_trip():
    tile = TileWindow(index=2, x1=0, y1=1920, x2=800, y2=3200)
    local_box = (120.5, 240.25, 380.5, 510.75)
    orig_box = map_tile_bbox_to_original(local_box, tile)
    assert orig_box == (120.5, 2160.25, 380.5, 2430.75)
    back_to_local = map_original_bbox_to_tile(orig_box, tile)
    assert back_to_local == local_box


def test_merge_deduplicates_overlap_and_prefers_unclipped_boundary_bubble():
    """
    A bubble positioned directly across the first tile cut at y=1280 (e.g. y=1100..1460):
    - In tile 0 (0..1280): clipped at bottom seam (local y=1100..1280 -> orig y=1100..1280)
    - In tile 1 (960..2240): completely visible inside tile 1 (local y=140..500 -> orig y=1100..1460)
    Merged output must produce exactly 1 complete bubble (110, 1100, 410, 1460).
    """
    full_h = 10500
    t0 = TileWindow(index=0, x1=0, y1=0, x2=800, y2=1280)
    t1 = TileWindow(index=1, x1=0, y1=960, x2=800, y2=2240)

    local_t0 = (110.0, 1100.0, 410.0, 1279.0)
    local_t1 = (110.0, 140.0, 410.0, 500.0)

    assert is_box_clipped_at_internal_boundary(local_t0, t0, full_h) is True
    assert is_box_clipped_at_internal_boundary(local_t1, t1, full_h) is False

    items = [
        TileDetectionItem(
            bbox=map_tile_bbox_to_original(local_t0, t0),
            region_type="bubble",
            score=0.95,  # Even if partial has slightly higher score, unclipped must win
            tile_index=0,
            clipped=True,
        ),
        TileDetectionItem(
            bbox=map_tile_bbox_to_original(local_t1, t1),
            region_type="bubble",
            score=0.88,
            tile_index=1,
            clipped=False,
        ),
    ]

    merged = merge_tile_detections(items)
    assert len(merged) == 1
    assert merged[0].bbox == (110.0, 1100.0, 410.0, 1460.0)
    assert merged[0].clipped is False


def test_merge_stitches_rare_adjacent_clipped_fragments():
    """
    If two clipped halves sit right on opposite sides of a seam without a full covering box,
    merge_tile_detections stitches them into one continuous box instead of splitting.
    """
    items = [
        TileDetectionItem(bbox=(100.0, 900.0, 350.0, 1280.0), region_type="bubble", score=0.80, tile_index=0, clipped=True),
        TileDetectionItem(bbox=(105.0, 1282.0, 348.0, 1620.0), region_type="bubble", score=0.82, tile_index=1, clipped=True),
    ]
    merged = merge_tile_detections(items)
    assert len(merged) == 1
    assert merged[0].bbox == (100.0, 900.0, 350.0, 1620.0)

