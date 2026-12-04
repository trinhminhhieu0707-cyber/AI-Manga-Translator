"""
Coordinate-based reading order fixture tests (NO real comic images)
plus non-AI recursive XY-cut panel splitting & fail-safe fallback tests
and low-resolution warning checks.
"""

from __future__ import annotations

import io
from typing import Any, Dict, List, Tuple
import numpy as np
from PIL import Image, ImageDraw
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.engines.panel_split import PanelRegion, assign_bubbles_to_panels, split_panels_xy_cut
from app.engines.reading_order import ReadingOrderNode, compute_reading_order
from app.engines.review_flags import check_low_resolution_warning
from app.models.bubble import Bubble
from app.pipeline.orchestrator import run_page_detect_pipeline
from app.providers.base import DetectionProvider, OCRProvider, OCRResultData, ProviderHealth, Region
from app.providers.registry import ProviderRegistry
from app.storage.file_store import FileStore


# ---------------------------------------------------------------------------
# 1. Pure Coordinate Reading-Order Fixtures (NO images; ready to extend with
#    real-page coordinates exported from debug_detect.py *_coords_fixture.json)
# ---------------------------------------------------------------------------

COORDINATE_LAYOUT_FIXTURES: List[Dict[str, Any]] = [
    {
        "name": "two_stacked_panels_rtl",
        "width": 1000,
        "height": 1400,
        "reading_direction": "rtl",
        "panels": [
            {"panel_id": "p_top", "order": 1, "bbox": [40, 40, 960, 660]},
            {"panel_id": "p_bot", "order": 2, "bbox": [40, 720, 960, 1360]},
        ],
        "bubbles": [
            {"id": "b1", "bbox": [650, 90, 900, 320], "panel_id": "p_top", "expected_order": 1},
            {"id": "b2", "bbox": [110, 120, 350, 360], "panel_id": "p_top", "expected_order": 2},
            {"id": "b3", "bbox": [660, 780, 910, 1020], "panel_id": "p_bot", "expected_order": 3},
            {"id": "b4", "bbox": [120, 810, 380, 1060], "panel_id": "p_bot", "expected_order": 4},
        ],
    },
    {
        "name": "grid_2x2_rtl",
        "width": 1200,
        "height": 1600,
        "reading_direction": "rtl",
        "panels": [
            {"panel_id": "p_tr", "order": 1, "bbox": [620, 40, 1160, 760]},
            {"panel_id": "p_tl", "order": 2, "bbox": [40, 40, 580, 760]},
            {"panel_id": "p_br", "order": 3, "bbox": [620, 820, 1160, 1560]},
            {"panel_id": "p_bl", "order": 4, "bbox": [40, 820, 580, 1560]},
        ],
        "bubbles": [
            {"id": "b_tl_1", "bbox": [120, 110, 360, 340], "panel_id": "p_tl", "expected_order": 3},
            {"id": "b_tr_1", "bbox": [900, 90, 1120, 310], "panel_id": "p_tr", "expected_order": 1},
            {"id": "b_tr_2", "bbox": [660, 360, 880, 620], "panel_id": "p_tr", "expected_order": 2},
            {"id": "b_bl_1", "bbox": [140, 890, 390, 1140], "panel_id": "p_bl", "expected_order": 5},
            {"id": "b_br_1", "bbox": [780, 880, 1060, 1180], "panel_id": "p_br", "expected_order": 4},
        ],
    },
    {
        "name": "tall_panel_beside_two_small_panels_rtl",
        "width": 1200,
        "height": 1600,
        "reading_direction": "rtl",
        "panels": [
            # Tall panel on right spans y=40..1560; two small panels stacked on left
            {"panel_id": "p_right_tall", "order": 1, "bbox": [620, 40, 1160, 1560]},
            {"panel_id": "p_left_top", "order": 2, "bbox": [40, 40, 580, 760]},
            {"panel_id": "p_left_bot", "order": 3, "bbox": [40, 820, 580, 1560]},
        ],
        "bubbles": [
            {"id": "r_top", "bbox": [850, 100, 1100, 400], "panel_id": "p_right_tall", "expected_order": 1},
            # Lower bubble inside tall panel must STILL be read before top-left small panel!
            {"id": "r_bot", "bbox": [720, 1020, 980, 1360], "panel_id": "p_right_tall", "expected_order": 2},
            {"id": "lt_1", "bbox": [140, 120, 420, 390], "panel_id": "p_left_top", "expected_order": 3},
            {"id": "lb_1", "bbox": [150, 910, 430, 1200], "panel_id": "p_left_bot", "expected_order": 4},
        ],
    },
    {
        "name": "webtoon_single_column",
        "width": 800,
        "height": 10000,
        "reading_direction": "rtl",
        "panels": [],
        "bubbles": [
            {"id": "w4", "bbox": [160, 8200, 460, 8560], "panel_id": None, "expected_order": 4},
            {"id": "w1", "bbox": [410, 220, 700, 560], "panel_id": None, "expected_order": 1},
            {"id": "w3", "bbox": [420, 4400, 710, 4760], "panel_id": None, "expected_order": 3},
            {"id": "w2", "bbox": [120, 1900, 400, 2260], "panel_id": None, "expected_order": 2},
        ],
    },
    {
        "name": "comic_ltr_grid_and_rows",
        "width": 1200,
        "height": 1600,
        "reading_direction": "ltr",
        "panels": [
            {"panel_id": "p_tl", "order": 1, "bbox": [40, 40, 580, 760]},
            {"panel_id": "p_tr", "order": 2, "bbox": [620, 40, 1160, 760]},
            {"panel_id": "p_bl", "order": 3, "bbox": [40, 820, 580, 1560]},
            {"panel_id": "p_br", "order": 4, "bbox": [620, 820, 1160, 1560]},
        ],
        "bubbles": [
            {"id": "c_tr", "bbox": [680, 100, 940, 350], "panel_id": "p_tr", "expected_order": 3},
            {"id": "c_tl_1", "bbox": [80, 90, 290, 310], "panel_id": "p_tl", "expected_order": 1},
            {"id": "c_tl_2", "bbox": [310, 340, 540, 590], "panel_id": "p_tl", "expected_order": 2},
            {"id": "c_br", "bbox": [760, 920, 1040, 1220], "panel_id": "p_br", "expected_order": 5},
            {"id": "c_bl", "bbox": [120, 900, 400, 1180], "panel_id": "p_bl", "expected_order": 4},
        ],
    },
    {
        "name": "three_horizontal_strips_two_tall_edge_text_free_11_regions_rtl",
        "width": 462,
        "height": 663,
        "reading_direction": "rtl",
        "panels": [],
        "bubbles": [
            {"id": "r01_edge_r", "bbox": [439.6, 321.6, 453.8, 624.9], "bubble_type": "unknown", "panel_id": None, "expected_order": 10},
            {"id": "r02_top_r", "bbox": [269.9, 110.4, 341.1, 124.5], "bubble_type": "unknown", "panel_id": None, "expected_order": 1},
            {"id": "r03_sp5", "bbox": [349.6, 196.4, 437.3, 330.3], "bubble_type": "speech", "panel_id": None, "expected_order": 3},
            {"id": "r04_sp6", "bbox": [355.9, 394.6, 437.3, 525.2], "bubble_type": "speech", "panel_id": None, "expected_order": 5},
            {"id": "r05_sp7", "bbox": [301.3, 476.3, 394.0, 618.7], "bubble_type": "speech", "panel_id": None, "expected_order": 6},
            {"id": "r06_top_l", "bbox": [54.7, 133.5, 265.6, 179.6], "bubble_type": "unknown", "panel_id": None, "expected_order": 2},
            {"id": "r07_sp8", "bbox": [74.5, 199.6, 165.5, 345.1], "bubble_type": "speech", "panel_id": None, "expected_order": 4},
            {"id": "r08_sp9", "bbox": [75.7, 395.2, 140.0, 492.3], "bubble_type": "speech", "panel_id": None, "expected_order": 7},
            {"id": "r09_edge_l", "bbox": [23.2, 44.3, 50.1, 625.7], "bubble_type": "unknown", "panel_id": None, "expected_order": 11},
            {"id": "r10_bot_r", "bbox": [237.5, 627.3, 439.3, 650.3], "bubble_type": "unknown", "panel_id": None, "expected_order": 8},
            {"id": "r11_bot_l", "bbox": [0.1, 631.4, 155.1, 660.7], "bubble_type": "unknown", "panel_id": None, "expected_order": 9},
        ],
    },
    {
        "name": "three_horizontal_strips_two_tall_edge_text_free_12_regions_rtl",
        "width": 736,
        "height": 1056,
        "reading_direction": "rtl",
        "panels": [],
        "bubbles": [
            {"id": "b01", "bbox": [432.4, 175.5, 542.4, 198.8], "bubble_type": "unknown", "panel_id": None, "expected_order": 1},
            {"id": "b02", "bbox": [85.7, 211.1, 425.7, 288.2], "bubble_type": "unknown", "panel_id": None, "expected_order": 2},
            {"id": "b03", "bbox": [31.1, 63.4, 81.9, 299.5], "bubble_type": "unknown", "panel_id": None, "expected_order": 3},
            {"id": "b04_edge_r", "bbox": [697.4, 510.1, 727.8, 1001.8], "bubble_type": "unknown", "panel_id": None, "expected_order": 11},
            {"id": "b05_sp5", "bbox": [554.6, 308.5, 698.6, 528.8], "bubble_type": "speech", "panel_id": None, "expected_order": 4},
            {"id": "b06_sp6", "bbox": [566.5, 626.5, 698.5, 838.2], "bubble_type": "speech", "panel_id": None, "expected_order": 6},
            {"id": "b07_sp7", "bbox": [476.3, 756.1, 630.7, 987.2], "bubble_type": "speech", "panel_id": None, "expected_order": 7},
            {"id": "b08_sp8", "bbox": [115.6, 316.0, 267.2, 552.4], "bubble_type": "speech", "panel_id": None, "expected_order": 5},
            {"id": "b09_sp9", "bbox": [117.9, 626.0, 226.3, 787.1], "bubble_type": "speech", "panel_id": None, "expected_order": 8},
            {"id": "b10_edge_l", "bbox": [28.8, 301.8, 81.9, 1005.1], "bubble_type": "unknown", "panel_id": None, "expected_order": 12},
            {"id": "b11", "bbox": [371.3, 996.9, 702.2, 1041.9], "bubble_type": "unknown", "panel_id": None, "expected_order": 9},
            {"id": "b12", "bbox": [0.0, 1000.9, 252.7, 1055.0], "bubble_type": "unknown", "panel_id": None, "expected_order": 10},
        ],
    },
    {
        "name": "slanted_gutter_bleed_page_rtl",
        "width": 800,
        "height": 1100,
        "reading_direction": "rtl",
        "panels": [],  # Full-bleed / diagonal gutters force panel split fallback
        "bubbles": [
            {"id": "b1_speech", "bbox": [490.0, 90.0, 690.0, 270.0], "bubble_type": "speech", "panel_id": None, "expected_order": 1},
            {"id": "b2_speech", "bbox": [110.0, 130.0, 290.0, 310.0], "bubble_type": "speech", "panel_id": None, "expected_order": 2},
            {"id": "b3_sfx", "bbox": [310.0, 450.0, 490.0, 560.0], "bubble_type": "unknown", "panel_id": None, "expected_order": 3},
            {"id": "b4_speech", "bbox": [460.0, 680.0, 670.0, 910.0], "bubble_type": "speech", "panel_id": None, "expected_order": 4},
            {"id": "b5_speech", "bbox": [90.0, 720.0, 270.0, 940.0], "bubble_type": "speech", "panel_id": None, "expected_order": 5},
        ],
    },
    {
        "name": "three_panel_narrow_gutter_rtl",
        "width": 562,
        "height": 853,
        "reading_direction": "rtl",
        "panels": [
            {"panel_id": "panel_001", "order": 1, "bbox": [23.0, 30.0, 537.0, 285.0]},
            {"panel_id": "panel_002", "order": 2, "bbox": [349.0, 310.0, 537.0, 801.0]},
            {"panel_id": "panel_003", "order": 3, "bbox": [23.0, 309.0, 344.0, 801.0]},
        ],
        "bubbles": [
            {"id": "b01", "bbox": [465.4, 43.6, 506.2, 115.9], "bubble_type": "speech", "panel_id": "panel_001", "expected_order": 1},
            {"id": "b02", "bbox": [417.1, 67.8, 476.5, 177.0], "bubble_type": "speech", "panel_id": "panel_001", "expected_order": 2},
            {"id": "b03", "bbox": [279.1, 71.0, 339.3, 184.5], "bubble_type": "speech", "panel_id": "panel_001", "expected_order": 3},
            {"id": "b04", "bbox": [162.3, 58.5, 216.1, 161.7], "bubble_type": "speech", "panel_id": "panel_001", "expected_order": 4},
            {"id": "b05", "bbox": [56.2, 73.5, 105.5, 177.2], "bubble_type": "speech", "panel_id": "panel_001", "expected_order": 5},
            {"id": "b06", "bbox": [413.6, 309.1, 537.0, 484.3], "bubble_type": "speech", "panel_id": "panel_002", "expected_order": 6},
            {"id": "b07", "bbox": [236.1, 308.3, 345.7, 515.5], "bubble_type": "speech", "panel_id": "panel_003", "expected_order": 7},
            {"id": "b08", "bbox": [318.0, 603.5, 421.9, 784.4], "bubble_type": "speech", "panel_id": "panel_003", "expected_order": 8},
            {"id": "b09", "bbox": [35.8, 549.1, 125.9, 746.4], "bubble_type": "speech", "panel_id": "panel_003", "expected_order": 9},
        ],
    },
]


def test_coordinate_fixtures_all_layouts():
    for fx in COORDINATE_LAYOUT_FIXTURES:
        panel_order_map = (
            {p["panel_id"]: p["order"] for p in fx["panels"]}
            if fx["panels"]
            else None
        )
        nodes = [
            ReadingOrderNode(
                item_id=b["id"],
                bbox=tuple(b["bbox"]),
                panel_id=b["panel_id"],
                bubble_type=b.get("bubble_type", "speech"),
            )
            for b in fx["bubbles"]
        ]
        got = compute_reading_order(
            nodes,
            reading_direction=fx["reading_direction"],
            page_width=fx["width"],
            page_height=fx["height"],
            panel_order=panel_order_map,
        )
        expected = {b["id"]: b["expected_order"] for b in fx["bubbles"]}
        assert got == expected, f"Mismatch on coordinate fixture {fx['name']}: got={got}, expected={expected}"


def test_non_transitive_band_clustering_and_tall_unknown_non_bridging():
    """
    Verify (1) staggered intermediate boxes cannot transitively pull separate rows into one band
    via bounding-box union, and (2) tall text_free/unknown edge strips preserve 5,8,6,7,9 speech order.
    """
    # 3 distinct speech bubbles in vertical chain vs separated rows (comparing against median center/h)
    nodes = [
        ReadingOrderNode(item_id="edge_tall", bbox=(20, 120, 70, 920), bubble_type="unknown"),
        ReadingOrderNode(item_id="r1_right", bbox=(550, 140, 700, 320), bubble_type="speech"),
        ReadingOrderNode(item_id="r1_left", bbox=(120, 150, 280, 330), bubble_type="speech"),
        ReadingOrderNode(item_id="r2_right_top", bbox=(550, 440, 700, 620), bubble_type="speech"),
        ReadingOrderNode(item_id="r2_right_bot", bbox=(480, 560, 630, 760), bubble_type="speech"),
        ReadingOrderNode(item_id="r2_left", bbox=(120, 445, 240, 590), bubble_type="speech"),
    ]
    order = compute_reading_order(nodes, reading_direction="rtl", page_width=740, page_height=1050)
    speech_seq = [k for k, _ in sorted(order.items(), key=lambda kv: kv[1]) if k != "edge_tall"]
    assert speech_seq == ["r1_right", "r1_left", "r2_right_top", "r2_right_bot", "r2_left"]
    assert order["edge_tall"] == 6


# ---------------------------------------------------------------------------
# 2. XY-Cut Panel Splitting (Synthetic Rectangles Only, NO comic images)
# ---------------------------------------------------------------------------

def _draw_synthetic_panel_layout(
    width: int,
    height: int,
    panel_rects: List[Tuple[int, int, int, int]],
    *,
    bg_color: Tuple[int, int, int] = (255, 255, 255),
    panel_fill: Tuple[int, int, int] = (205, 210, 218),
    panel_outline: Tuple[int, int, int] = (20, 20, 20),
) -> Image.Image:
    """Create a synthetic page with uniform light/dark background & gutters."""
    img = Image.new("RGB", (width, height), bg_color)
    draw = ImageDraw.Draw(img)
    for x1, y1, x2, y2 in panel_rects:
        draw.rectangle([x1, y1, x2, y2], fill=panel_fill, outline=panel_outline, width=4)
    return img


def test_xy_cut_splits_two_stacked_panels_and_2x2_grid():
    # 2 stacked panels
    img_stacked = _draw_synthetic_panel_layout(1000, 1400, [(40, 40, 960, 650), (40, 720, 960, 1350)])
    res1 = split_panels_xy_cut(img_stacked, reading_direction="rtl")
    assert res1.used_fallback is False
    assert len(res1.panels) == 2
    assert res1.panels[0].bbox[1] < res1.panels[1].bbox[1]

    # 2x2 grid (RTL: TR -> TL -> BR -> BL)
    img_grid = _draw_synthetic_panel_layout(
        1200,
        1600,
        [
            (40, 40, 560, 740),     # TL
            (630, 40, 1160, 740),   # TR
            (40, 820, 560, 1540),   # BL
            (630, 820, 1160, 1540), # BR
        ],
    )
    res_rtl = split_panels_xy_cut(img_grid, reading_direction="rtl")
    assert res_rtl.used_fallback is False
    assert len(res_rtl.panels) == 4
    centers_rtl = [((p.bbox[0] + p.bbox[2]) / 2, (p.bbox[1] + p.bbox[3]) / 2) for p in res_rtl.panels]
    assert centers_rtl[0][0] > 600 and centers_rtl[0][1] < 800  # TR first
    assert centers_rtl[1][0] < 600 and centers_rtl[1][1] < 800  # TL second
    assert centers_rtl[2][0] > 600 and centers_rtl[2][1] > 800  # BR third
    assert centers_rtl[3][0] < 600 and centers_rtl[3][1] > 800  # BL fourth

    # Same 2x2 grid in LTR: TL -> TR -> BL -> BR
    res_ltr = split_panels_xy_cut(img_grid, reading_direction="ltr")
    centers_ltr = [((p.bbox[0] + p.bbox[2]) / 2, (p.bbox[1] + p.bbox[3]) / 2) for p in res_ltr.panels]
    assert centers_ltr[0][0] < 600 and centers_ltr[0][1] < 800  # TL first
    assert centers_ltr[1][0] > 600 and centers_ltr[1][1] < 800  # TR second


def test_xy_cut_tall_panel_beside_two_small_panels():
    # Tall right panel (x=630..1160, y=40..1540) + 2 small stacked left panels
    img = _draw_synthetic_panel_layout(
        1200,
        1600,
        [
            (630, 40, 1160, 1540),
            (40, 40, 560, 740),
            (40, 820, 560, 1540),
        ],
    )
    res = split_panels_xy_cut(img, reading_direction="rtl")
    assert res.used_fallback is False
    assert len(res.panels) == 3
    # Panel 1 must be the tall right panel; Panel 2 = top-left; Panel 3 = bottom-left
    assert res.panels[0].bbox[0] >= 600
    assert res.panels[1].bbox[2] <= 600 and res.panels[1].bbox[3] <= 800
    assert res.panels[2].bbox[2] <= 600 and res.panels[2].bbox[1] >= 800

    # Assign bubbles & compute reading order end-to-end
    bubbles = [
        (720.0, 1020.0, 980.0, 1360.0),  # lower bubble inside tall right panel -> MUST be #2!
        (140.0, 120.0, 420.0, 390.0),    # top-left panel -> #3
        (850.0, 100.0, 1100.0, 400.0),   # upper bubble inside tall right panel -> #1
        (150.0, 910.0, 430.0, 1200.0),   # bottom-left panel -> #4
    ]
    assigned = assign_bubbles_to_panels(bubbles, res.panels)
    nodes = [
        ReadingOrderNode(item_id=str(i), bbox=bubbles[i], panel_id=assigned[i].panel_id if assigned[i] else None)
        for i in range(len(bubbles))
    ]
    order = compute_reading_order(
        nodes,
        reading_direction="rtl",
        page_width=1200,
        page_height=1600,
        panel_order={p.panel_id: p.order for p in res.panels},
    )
    assert order == {"2": 1, "0": 2, "1": 3, "3": 4}


def test_xy_cut_fail_safe_fallback_and_config_disable():
    # 1. Disabled via config
    img = _draw_synthetic_panel_layout(1000, 1400, [(40, 40, 960, 650), (40, 720, 960, 1350)])
    disabled_res = split_panels_xy_cut(img, enabled=False)
    assert disabled_res.used_fallback is True
    assert disabled_res.fallback_reason == "disabled_by_config"
    assert disabled_res.panels == []

    # 2. Full-bleed borderless page with no clean gutters -> safe fallback
    bleed_img = Image.new("RGB", (1000, 1400), (180, 180, 180))
    bleed_res = split_panels_xy_cut(bleed_img, enabled=True)
    assert bleed_res.used_fallback is True
    assert bleed_res.fallback_reason == "no_clean_gutters_found"
    assert bleed_res.panels == []


def test_xy_cut_dark_gutters_and_fail_safe():
    # 1. Black background + noisy dark gutters, 3 strips (bottom strip split RTL into 2 panels -> 4 total)
    rng = np.random.default_rng(42)
    base = rng.integers(0, 14, size=(1056, 736), dtype=np.uint8)
    img = Image.fromarray(np.stack([base, base, base], axis=-1), mode="RGB")
    draw = ImageDraw.Draw(img)
    rects = [
        (45, 70, 695, 285),     # Strip 1 (top)
        (45, 315, 710, 595),    # Strip 2 (mid)
        (240, 630, 710, 1020),  # Strip 3 right
        (45, 630, 215, 1020),   # Strip 3 left
    ]
    for x1, y1, x2, y2 in rects:
        draw.rectangle([x1, y1, x2, y2], fill=(165, 170, 178), outline=(240, 240, 240), width=3)

    res = split_panels_xy_cut(img, reading_direction="rtl")
    assert res.used_fallback is False
    assert res.fallback_reason is None
    assert len(res.panels) == 4
    # Order: P1 (top), P2 (mid), P3 (bot-right), P4 (bot-left)
    assert res.panels[0].bbox[3] <= 300
    assert 300 <= res.panels[1].bbox[1] and res.panels[1].bbox[3] <= 610
    assert res.panels[2].bbox[0] >= 220 and res.panels[2].bbox[1] >= 610
    assert res.panels[3].bbox[2] <= 230 and res.panels[3].bbox[1] >= 610

    # End-to-end bubble reading order across those dark-gutter panels
    bubbles = [
        (554.0, 310.0, 695.0, 528.0),  # 1 in strip 2 (P2 right)
        (115.0, 316.0, 267.0, 552.0),  # 2 in strip 2 (P2 left)
        (566.0, 635.0, 698.0, 838.0),  # 3 in P3 top
        (476.0, 756.0, 630.0, 987.0),  # 4 in P3 bot
        (118.0, 635.0, 220.0, 790.0),  # 5 in P4
    ]
    assigned = assign_bubbles_to_panels(bubbles, res.panels)
    nodes = [
        ReadingOrderNode(
            item_id=str(i),
            bbox=bubbles[i],
            panel_id=assigned[i].panel_id if assigned[i] else None,
            bubble_type="speech",
        )
        for i in range(len(bubbles))
    ]
    order = compute_reading_order(
        nodes,
        reading_direction="rtl",
        page_width=736,
        page_height=1056,
        panel_order={p.panel_id: p.order for p in res.panels},
    )
    assert order == {"0": 1, "1": 2, "2": 3, "3": 4, "4": 5}

    # 2. Charcoal dark background (32, 32, 32) 2x2 LTR panels
    charcoal_img = _draw_synthetic_panel_layout(
        1000,
        1200,
        [(40, 40, 470, 560), (530, 40, 960, 560), (40, 630, 470, 1150), (530, 630, 960, 1150)],
        bg_color=(32, 32, 32),
        panel_fill=(215, 215, 215),
        panel_outline=(245, 245, 245),
    )
    res_ltr = split_panels_xy_cut(charcoal_img, reading_direction="ltr")
    assert res_ltr.used_fallback is False
    assert len(res_ltr.panels) == 4
    c0x = (res_ltr.panels[0].bbox[0] + res_ltr.panels[0].bbox[2]) / 2
    c1x = (res_ltr.panels[1].bbox[0] + res_ltr.panels[1].bbox[2]) / 2
    assert c0x < 500 < c1x  # TL then TR for LTR

    # 3. High-variance dark halftone texture across page (low mean, HIGH std) -> MUST fail safely!
    checker = np.zeros((1000, 800), dtype=np.uint8)
    checker[::2, ::2] = 75
    checker[1::2, 1::2] = 65
    # Frame two bright squares without clean uniform dark gutters (checkerboard separates them with std > 14)
    checker_img = Image.fromarray(np.stack([checker, checker, checker], axis=-1), mode="RGB")
    cdraw = ImageDraw.Draw(checker_img)
    cdraw.rectangle([40, 40, 760, 460], fill=(220, 220, 220))
    cdraw.rectangle([40, 540, 760, 960], fill=(220, 220, 220))
    res_tex = split_panels_xy_cut(checker_img, gutter_std_threshold=10.0)
    assert res_tex.used_fallback is True
    assert res_tex.fallback_reason == "no_clean_gutters_found"


def test_tall_text_free_ocr_safeguard_synthetic_cases():
    """
    Synthetic coordinate tests (language-agnostic):
    (a) Tall interior text_free with high OCR stays in its natural reading position
        AND never expands/bridges separate speech bands.
    (b) Ultra-narrow page-edge strip with low OCR goes to the end.
    (c) Long multi-panel vertical text_free column with low OCR goes to the end.
    """
    # Case (a): Top speech strip -> Middle panel containing tall high-OCR interior dialogue -> Bottom speech strip
    nodes_a = [
        ReadingOrderNode(item_id="top_r", bbox=(520, 80, 710, 230), bubble_type="speech"),
        ReadingOrderNode(item_id="mid_r", bbox=(520, 320, 700, 500), bubble_type="speech"),
        ReadingOrderNode(
            item_id="mid_tall_tf",
            bbox=(330, 300, 440, 760),  # h=460 >= 0.35*1200, inside panel interior
            bubble_type="unknown",
            ocr_confidence=0.95,
            ocr_text="DIALOGUE_COLUMN",
            panel_bbox=(40, 280, 760, 850),
        ),
        ReadingOrderNode(item_id="mid_l", bbox=(100, 340, 260, 510), bubble_type="speech"),
        ReadingOrderNode(item_id="bot_r", bbox=(500, 900, 710, 1080), bubble_type="speech"),
    ]
    order_a = compute_reading_order(nodes_a, reading_direction="rtl", page_width=800, page_height=1200)
    assert order_a == {
        "top_r": 1,
        "mid_r": 2,
        "mid_tall_tf": 3,
        "mid_l": 4,
        "bot_r": 5,
    }

    # Verify same tall high-OCR interior text_free WITHOUT panel_bbox still does NOT bridge two speech bands!
    nodes_a_no_bridge = [
        ReadingOrderNode(item_id="band1_r", bbox=(520, 300, 700, 460), bubble_type="speech"),
        ReadingOrderNode(item_id="band1_l", bbox=(100, 310, 260, 470), bubble_type="speech"),
        ReadingOrderNode(
            item_id="tall_mid_tf",
            bbox=(340, 290, 440, 800),
            bubble_type="unknown",
            ocr_confidence=0.94,
            ocr_text="NARRATION_TEXT",
        ),
        ReadingOrderNode(item_id="band2_r", bbox=(510, 620, 690, 790), bubble_type="speech"),
        ReadingOrderNode(item_id="band2_l", bbox=(110, 630, 260, 800), bubble_type="speech"),
    ]
    order_nb = compute_reading_order(nodes_a_no_bridge, reading_direction="rtl", page_width=800, page_height=1200)
    speech_nb = [k for k, _ in sorted(order_nb.items(), key=lambda kv: kv[1]) if k != "tall_mid_tf"]
    assert speech_nb == ["band1_r", "band1_l", "band2_r", "band2_l"]
    assert order_nb["tall_mid_tf"] < order_nb["band2_l"]

    # Case (b): Ultra-narrow page-edge strip with low OCR -> pushed to the very end
    nodes_b = [
        ReadingOrderNode(item_id="s1", bbox=(520, 120, 700, 300), bubble_type="speech"),
        ReadingOrderNode(item_id="s2", bbox=(120, 140, 300, 320), bubble_type="speech"),
        ReadingOrderNode(item_id="s3", bbox=(520, 500, 700, 700), bubble_type="speech"),
        ReadingOrderNode(
            item_id="edge_low",
            bbox=(742, 180, 788, 920),
            bubble_type="unknown",
            ocr_confidence=0.52,
            ocr_text="NOISY_MARGIN",
        ),
    ]
    order_b = compute_reading_order(nodes_b, reading_direction="rtl", page_width=800, page_height=1200)
    assert [k for k, _ in sorted(order_b.items(), key=lambda kv: kv[1])] == ["s1", "s2", "s3", "edge_low"]

    # Case (c): Tall multi-panel interior column with low OCR -> pushed to the very end
    nodes_c = [
        ReadingOrderNode(item_id="p1_s", bbox=(500, 100, 700, 280), bubble_type="speech"),
        ReadingOrderNode(item_id="p2_s", bbox=(500, 540, 700, 720), bubble_type="speech"),
        ReadingOrderNode(
            item_id="multi_panel_low",
            bbox=(340, 140, 420, 920),
            bubble_type="unknown",
            ocr_confidence=0.61,
            ocr_text="MULTI_PANEL_LOW",
            panel_bbox=(60, 60, 740, 460),
        ),
    ]
    order_c = compute_reading_order(nodes_c, reading_direction="rtl", page_width=800, page_height=1200)
    assert [k for k, _ in sorted(order_c.items(), key=lambda kv: kv[1])] == ["p1_s", "p2_s", "multi_panel_low"]


def test_xy_cut_slanted_gutters_and_full_bleed_fallback_and_speech_order():
    """
    Synthetic slanted-gutter + full-bleed comic page:
    no axis-aligned horizontal or vertical gutter spans the full width/height -> XY-cut MUST
    safely fall back (no_clean_gutters_found) and reading order places speech #1,#2,#4,#5 properly.
    """
    img = Image.new("RGB", (800, 1100), (140, 145, 152))  # full-bleed shaded artwork to edges
    draw = ImageDraw.Draw(img)
    # Angled panel shapes leaving only diagonal white slits (no full horizontal/vertical cut line)
    draw.polygon([(40, 20), (770, 20), (770, 460), (40, 320)], fill=(190, 195, 200), outline=(255, 255, 255))
    draw.line([(0, 330), (800, 510)], fill=(255, 255, 255), width=18)
    draw.line([(0, 630), (800, 790)], fill=(255, 255, 255), width=18)
    draw.line([(460, 350), (310, 1100)], fill=(255, 255, 255), width=16)

    res = split_panels_xy_cut(img, reading_direction="rtl")
    assert res.used_fallback is True
    assert res.fallback_reason == "no_clean_gutters_found"
    assert res.panels == []

    slanted_fx = next(f for f in COORDINATE_LAYOUT_FIXTURES if f["name"] == "slanted_gutter_bleed_page_rtl")
    nodes = [
        ReadingOrderNode(
            item_id=b["id"],
            bbox=tuple(b["bbox"]),
            panel_id=None,
            bubble_type=b["bubble_type"],
        )
        for b in slanted_fx["bubbles"]
    ]
    order = compute_reading_order(nodes, reading_direction="rtl", page_width=800, page_height=1100)
    ordered_ids = [k for k, _ in sorted(order.items(), key=lambda kv: kv[1])]
    assert ordered_ids == ["b1_speech", "b2_speech", "b3_sfx", "b4_speech", "b5_speech"]
    speech_order = [order[b["id"]] for b in slanted_fx["bubbles"] if b["bubble_type"] == "speech"]
    assert speech_order == [1, 2, 4, 5]


def test_xy_cut_narrow_gutter_and_anti_false_cut_guards():
    """
    Synthetic regression suite for narrow relative gutters + anti-false-cut guards:
    1) Large blank white region inside single panel ('nền trắng lớn') -> NOT cut.
    2) White shirt / white speech bubble inside a single panel -> NOT cut.
    3) Real narrow 4px white gutter crossed locally by a bubble ('panel khe hẹp thật') -> splits 3 panels + preserves 1..9 flow.
    4) Single panel with no gutter ('panel không có khe') -> safe fallback.
    5) 1px hairline below relative floor -> NOT cut.
    """
    # 1. Large blank white background inside one single panel (wide empty interior gap >= 200px)
    large_white_img = Image.new("RGB", (800, 1000), (255, 255, 255))
    lwd = ImageDraw.Draw(large_white_img)
    lwd.rectangle([30, 30, 770, 970], outline=(20, 20, 20), width=4)
    # Dark content bottom strip + left/right objects leaving a ~380px wide blank white sky (~84% white)
    lwd.rectangle([34, 830, 766, 966], fill=(95, 95, 95))
    lwd.rectangle([34, 60, 190, 830], fill=(130, 130, 130))
    lwd.rectangle([590, 60, 766, 830], fill=(130, 130, 130))
    res_large_white = split_panels_xy_cut(large_white_img, reading_direction="rtl")
    assert res_large_white.used_fallback is True
    assert res_large_white.fallback_reason == "no_clean_gutters_found"

    # 2a. White shirt / empty white column inside a single framed panel
    shirt_img = Image.new("RGB", (800, 1000), (255, 255, 255))
    sd = ImageDraw.Draw(shirt_img)
    sd.rectangle([30, 30, 770, 970], fill=(160, 165, 170), outline=(15, 15, 15), width=5)
    # Tall narrow white shirt fold strip (18px wide, enclosed at top & bottom by panel outline)
    sd.rectangle([390, 38, 408, 860], fill=(255, 255, 255))
    res_shirt = split_panels_xy_cut(shirt_img, reading_direction="rtl")
    assert res_shirt.used_fallback is True
    assert res_shirt.fallback_reason == "no_clean_gutters_found"

    # 2b. White speech bubble filled with text strokes inside one panel
    bubble_img = Image.new("RGB", (800, 1000), (255, 255, 255))
    bd = ImageDraw.Draw(bubble_img)
    bd.rectangle([30, 30, 770, 970], fill=(170, 170, 175), outline=(20, 20, 20), width=4)
    bd.rectangle([280, 40, 520, 960], fill=(255, 255, 255), outline=(20, 20, 20), width=3)
    for ty in range(90, 900, 32):
        bd.rectangle([330, ty, 470, ty + 14], fill=(20, 20, 20))
    res_bubble = split_panels_xy_cut(bubble_img, reading_direction="rtl")
    assert res_bubble.used_fallback is True
    assert res_bubble.fallback_reason == "no_clean_gutters_found"

    # 3. Real 3-panel page with narrow 4px vertical white gutter in bottom strip crossed ~14% by bubble #8
    narrow_img = Image.new("RGB", (562, 853), (255, 255, 255))
    nd = ImageDraw.Draw(narrow_img)
    # Top P1 (full width)
    nd.rectangle([23, 30, 537, 285], fill=(195, 200, 208), outline=(25, 25, 25), width=3)
    # Bottom P3 (left) and P2 (right), separated ONLY by a 4px white gutter at x=344..348
    nd.rectangle([23, 309, 344, 801], fill=(195, 200, 208), outline=(25, 25, 25), width=3)
    nd.rectangle([348, 309, 537, 801], fill=(195, 200, 208), outline=(25, 25, 25), width=3)
    # Cross-gutter bubble outline crossing x=318..422 across y=615..735 (~24% of bottom strip height)
    nd.rectangle([318, 615, 422, 735], fill=(255, 255, 255), outline=(10, 10, 10), width=4)
    for ry in range(635, 720, 24):
        nd.rectangle([335, ry, 405, ry + 10], fill=(15, 15, 15))

    # Without ignoring the cross-gutter bubble and with allow_relaxed=False (default), strict 0.96
    # splits only top P1 vs bottom strip -> 2 strict panels (no risky relaxed guesswork).
    res_no_ign = split_panels_xy_cut(narrow_img, reading_direction="rtl")
    assert res_no_ign.used_fallback is False
    assert res_no_ign.confidence == "strict"
    assert len(res_no_ign.panels) == 2

    # When detector-found bubble bbox is excluded from gutter measurement, strict 0.96 cleanly splits all 3 panels.
    res_narrow = split_panels_xy_cut(
        narrow_img,
        reading_direction="rtl",
        ignore_bboxes=[(318.0, 615.0, 422.0, 735.0)],
    )
    assert res_narrow.used_fallback is False
    assert res_narrow.confidence == "strict"
    assert len(res_narrow.panels) == 3
    assert res_narrow.panels[0].bbox[3] <= 290
    assert res_narrow.panels[1].bbox[0] >= 340
    assert res_narrow.panels[2].bbox[2] <= 355

    # Verify cross-gutter bubble assignment + reading order matches the 3-panel fixture (1..9)
    fx3 = next(f for f in COORDINATE_LAYOUT_FIXTURES if f["name"] == "three_panel_narrow_gutter_rtl")
    panel_objs = [PanelRegion(panel_id=p["panel_id"], order=p["order"], bbox=tuple(p["bbox"])) for p in fx3["panels"]]
    bboxes3 = [tuple(b["bbox"]) for b in fx3["bubbles"]]
    assigned3 = assign_bubbles_to_panels(bboxes3, panel_objs)
    nodes3 = [
        ReadingOrderNode(
            item_id=b["id"],
            bbox=tuple(b["bbox"]),
            panel_id=assigned3[i].panel_id if assigned3[i] else None,
            bubble_type=b["bubble_type"],
        )
        for i, b in enumerate(fx3["bubbles"])
    ]
    ord3 = compute_reading_order(
        nodes3,
        reading_direction="rtl",
        page_width=fx3["width"],
        page_height=fx3["height"],
        panel_order={p.panel_id: p.order for p in panel_objs},
    )
    assert [ord3[b["id"]] for b in fx3["bubbles"]] == list(range(1, 10))

    # 4. Single panel with NO gutter -> safe fallback
    no_gutter_img = Image.new("RGB", (600, 800), (255, 255, 255))
    ngd = ImageDraw.Draw(no_gutter_img)
    ngd.rectangle([20, 20, 580, 780], fill=(175, 180, 185), outline=(15, 15, 15), width=4)
    res_no_gutter = split_panels_xy_cut(no_gutter_img, reading_direction="rtl")
    assert res_no_gutter.used_fallback is True
    assert res_no_gutter.fallback_reason == "no_clean_gutters_found"

    # 5. 1px white hairline below 3px relative floor -> does NOT trigger false cut
    hairline_img = Image.new("RGB", (562, 853), (255, 255, 255))
    hd = ImageDraw.Draw(hairline_img)
    hd.rectangle([23, 30, 537, 801], fill=(180, 185, 190), outline=(20, 20, 20), width=4)
    hd.line([(280, 30), (280, 801)], fill=(255, 255, 255), width=1)
    res_hairline = split_panels_xy_cut(hairline_img, reading_direction="rtl")
    assert res_hairline.used_fallback is True
    assert res_hairline.fallback_reason == "no_clean_gutters_found"


# ---------------------------------------------------------------------------
# 3. Low-Resolution Warning + Pipeline Panel Persistence Integration
# ---------------------------------------------------------------------------

def test_low_resolution_warning_helper():
    assert check_low_resolution_warning(1200, 1700, 800) is None
    assert check_low_resolution_warning(600, 800, 800) is None
    warn = check_low_resolution_warning(500, 720, 800)
    assert warn is not None
    assert "720px < 800px" in warn


class _TestDoublePanelDet(DetectionProvider):
    __test__ = False
    name = "test_double_panel_det"
    version = "0.0"
    capabilities = ["bubble"]
    supported_languages = ["*"]
    requires_gpu = False
    license = "TEST-DOUBLE"
    status = "IMPLEMENTED"

    def is_loaded(self) -> bool:
        return True

    def unload(self) -> None:
        return None

    def healthcheck(self) -> ProviderHealth:
        return ProviderHealth(True, True, True, "TEST DOUBLE")

    def detect(self, image: Image.Image) -> List[Region]:
        return [
            Region(bbox=(100.0, 90.0, 260.0, 220.0), region_type="bubble", score=0.9),
            Region(bbox=(115.0, 110.0, 245.0, 200.0), region_type="text_bubble", score=0.9),
            Region(bbox=(100.0, 410.0, 260.0, 560.0), region_type="bubble", score=0.9),
            Region(bbox=(115.0, 430.0, 245.0, 540.0), region_type="text_bubble", score=0.9),
        ]


class _TestDoublePanelOCR(OCRProvider):
    __test__ = False
    name = "test_double_panel_ocr"
    version = "0.0"
    capabilities = ["ocr_vertical"]
    supported_languages = ["ja"]
    requires_gpu = False
    license = "TEST-DOUBLE"
    status = "IMPLEMENTED"

    def is_loaded(self) -> bool:
        return True

    def unload(self) -> None:
        return None

    def healthcheck(self) -> ProviderHealth:
        return ProviderHealth(True, True, True, "TEST DOUBLE")

    def recognize(self, crop: Image.Image, lang_hint: str = "ja") -> OCRResultData:
        return OCRResultData(text="テスト", lang="ja", confidence=0.95, orientation="vertical")


def test_pipeline_persists_panel_id_and_low_resolution_warning(
    client: TestClient,
    db_session: Session,
    temp_storage: FileStore,
    monkeypatch,
):
    # Upload a low-resolution (500x700 < 800) synthetic page with 2 stacked panels
    img = _draw_synthetic_panel_layout(500, 700, [(30, 30, 470, 320), (30, 370, 470, 670)])
    buf = io.BytesIO()
    img.save(buf, format="PNG")

    p = client.post("/api/v1/projects", json={"title": "Panel & LowRes Test"}).json()
    c = client.post(f"/api/v1/projects/{p['id']}/chapters", json={"title": "Ch1", "chapter_number": 1}).json()
    up = client.post(
        f"/api/v1/chapters/{c['id']}/upload",
        files=[("files", ("lowres_panels.png", io.BytesIO(buf.getvalue()), "image/png"))],
    ).json()
    page_id = up["accepted"][0]["id"]
    assert up["accepted"][0]["low_resolution"] is True
    assert "700px < 800px" in up["accepted"][0]["low_resolution_warning"]

    reg = ProviderRegistry()
    reg.register_detection(_TestDoublePanelDet())
    reg.register_ocr(_TestDoublePanelOCR())

    import app.pipeline.orchestrator as orch
    monkeypatch.setattr(orch, "FileStore", lambda root=None: temp_storage)

    settings = Settings(LOW_RESOLUTION_LONG_EDGE_THRESHOLD=800, ENABLE_XY_CUT_PANEL_SPLIT=True)
    ctx = run_page_detect_pipeline(db_session, page_id, settings=settings, registry=reg, file_store=temp_storage)
    assert ctx.panel_split_fallback is False
    assert ctx.panel_split_confidence == "strict"
    assert len(ctx.panels) == 2

    # Verify panel_id + panel_bbox persisted on Bubble rows & exposed in API
    bubbles_res = client.get(f"/api/v1/pages/{page_id}/bubbles")
    assert bubbles_res.status_code == 200
    data = bubbles_res.json()
    assert data["low_resolution"] is True
    assert data["panel_split_used"] is True
    assert data["panel_split_fallback"] is False
    assert data["panel_split_confidence"] == "strict"
    assert len(data["warnings"]) >= 1
    assert data["bubbles"][0]["panel_id"] == "panel_001"
    assert data["bubbles"][1]["panel_id"] == "panel_002"
    assert "panel_bbox" in data["bubbles"][0]["geometry"]


def test_xy_cut_dark_hair_no_false_split_and_confidence_gating(
    client: TestClient,
    db_session: Session,
    temp_storage: FileStore,
    monkeypatch,
):
    """
    1) Dark-background page whose middle strip contains a vertical dark-hair slice (~89% dark)
       MUST NOT be split into extra panels under default strict 0.96 mode.
    2) Legacy relaxed branch (0.85) triggers a false split with confidence='relaxed'.
    3) Pipeline ignores panel_id grouping and emits warnings when panel_split_confidence=='relaxed'.
    """
    # 1 & 2. Dark background (5,5,5), 2 stacked horizontal strips (top y=40..175, bottom y=198..380)
    dark_img = Image.new("RGB", (462, 430), (5, 5, 5))
    dd = ImageDraw.Draw(dark_img)
    dd.rectangle([26, 40, 438, 175], fill=(80, 82, 90))
    dd.rectangle([26, 198, 438, 380], fill=(95, 98, 108))
    # 4px dark-hair vertical column at x=344..347 inside Strip 2, interrupted by a ~11.5% tonal break
    # at y=310..330 (42,42,42 > dark mask hi=34) -> raw dark frac ~0.885, longest run ~0.612.
    dd.rectangle([344, 198, 347, 380], fill=(6, 6, 6))
    dd.rectangle([344, 310, 347, 330], fill=(42, 42, 42))
    # Two speech bubbles inside Strip 2 on right and left
    dd.rectangle([380, 215, 430, 290], fill=(250, 250, 250), outline=(10, 10, 10), width=2)
    dd.rectangle([60, 225, 130, 305], fill=(250, 250, 250), outline=(10, 10, 10), width=2)

    bubbles_dark = [(380.0, 215.0, 430.0, 290.0), (60.0, 225.0, 130.0, 305.0)]
    res_strict = split_panels_xy_cut(
        dark_img,
        reading_direction="rtl",
        ignore_bboxes=bubbles_dark,
        allow_relaxed=False,
    )
    assert res_strict.used_fallback is False
    assert res_strict.confidence == "strict"
    assert len(res_strict.panels) == 2

    res_legacy_relaxed = split_panels_xy_cut(
        dark_img,
        reading_direction="rtl",
        ignore_bboxes=bubbles_dark,
        allow_relaxed=True,
        relaxed_gutter_ratio=0.85,
        relaxed_min_contiguous_ratio=0.50,
    )
    assert len(res_legacy_relaxed.panels) == 3
    assert res_legacy_relaxed.confidence == "relaxed"

    # 3. End-to-end relaxed split confidence gating in pipeline + API:
    # Build 2 stacked panels whose 23px horizontal gutter (y=321..343) is <= max_relaxed_w (36px)
    # and has a ~5% ink smudge on the right (x=445..467) -> ~94.8% white (<0.96 strict, >=0.93 relaxed)
    # with contiguous white run ~94.1% (>=0.70 relaxed).
    rel_img = _draw_synthetic_panel_layout(500, 700, [(30, 30, 470, 320), (30, 344, 470, 670)])
    rd = ImageDraw.Draw(rel_img)
    rd.rectangle([445, 320, 467, 344], fill=(30, 30, 30))

    assert split_panels_xy_cut(rel_img, reading_direction="rtl", allow_relaxed=False).used_fallback is True
    res_rel_check = split_panels_xy_cut(
        rel_img,
        reading_direction="rtl",
        allow_relaxed=True,
        relaxed_gutter_ratio=0.93,
        relaxed_min_contiguous_ratio=0.70,
    )
    assert res_rel_check.used_fallback is False
    assert res_rel_check.confidence == "relaxed"
    assert len(res_rel_check.panels) == 2

    buf = io.BytesIO()
    rel_img.save(buf, format="PNG")
    p = client.post("/api/v1/projects", json={"title": "Relaxed Split Gate Test"}).json()
    c = client.post(f"/api/v1/projects/{p['id']}/chapters", json={"title": "Ch1", "chapter_number": 1}).json()
    up = client.post(
        f"/api/v1/chapters/{c['id']}/upload",
        files=[("files", ("relaxed_panels.png", io.BytesIO(buf.getvalue()), "image/png"))],
    ).json()
    page_id = up["accepted"][0]["id"]

    reg = ProviderRegistry()
    reg.register_detection(_TestDoublePanelDet())
    reg.register_ocr(_TestDoublePanelOCR())

    import app.pipeline.orchestrator as orch
    monkeypatch.setattr(orch, "FileStore", lambda root=None: temp_storage)

    settings = Settings(
        LOW_RESOLUTION_LONG_EDGE_THRESHOLD=800,
        ENABLE_XY_CUT_PANEL_SPLIT=True,
        ENABLE_RELAXED_PANEL_SPLIT=True,
        PANEL_RELAXED_GUTTER_RATIO=0.93,
        PANEL_RELAXED_MIN_CONTIGUOUS_RATIO=0.70,
    )
    ctx = run_page_detect_pipeline(db_session, page_id, settings=settings, registry=reg, file_store=temp_storage)
    assert ctx.panel_split_confidence == "relaxed"
    assert "panel_split_confidence:relaxed" in ctx.warnings

    bubbles_res = client.get(f"/api/v1/pages/{page_id}/bubbles")
    assert bubbles_res.status_code == 200
    data = bubbles_res.json()
    assert data["panel_split_confidence"] == "relaxed"
    assert any("relaxed" in w.lower() for w in data["warnings"])
    assert all(b["panel_id"] is None for b in data["bubbles"])


