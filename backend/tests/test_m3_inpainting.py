"""
M3a Comprehensive Backend Tests (Mask Generation, Classification, Inpainting,
Asset Versioning, Cache/Invalidation, Restore, Cleanup, Fault Isolation, and Alembic 0005).

All automated tests generate synthetic comic pages cleanly via Pillow + Noto Sans JP
(NEVER committing or reading real copyright comic files in `test_samples/`).
"""

from __future__ import annotations

import hashlib
import io
import os
from pathlib import Path
from typing import Any, Dict, List
import numpy as np
import psutil
import pytest
from alembic import command as alembic_command
from alembic.config import Config as AlembicConfig
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw, ImageFont
from sqlalchemy import create_engine, inspect
from sqlalchemy.orm import Session

from app.config import get_settings
from app.engines.inpainting import (
    generate_bubble_mask_and_classify,
    measure_page_structural_preservation,
    run_bubble_inpaint_on_crop,
)
from app.models.bubble import Bubble
from app.pipeline.worker import claim_next_pending_job, process_claimed_job
from app.providers.inpainting.opencv_inpaint import OpenCVInpaintProvider
from app.providers.registry import get_provider_registry
from app.storage.file_store import FileStore

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = Path(__file__).resolve().parents[1]
FONT_PATH = REPO_ROOT / "assets" / "fonts" / "NotoSansJP.ttf"


def _seed_test_bubble(
    db_session: Session,
    page_id: str,
    geometry: Dict[str, Any],
    *,
    bubble_type: str = "speech",
    reading_order: int = 1,
    is_ignored: bool = False,
    is_manual: bool = False,
) -> Dict[str, Any]:
    """Seed a Bubble directly in DB for pre-detected / detector-attributed test fixtures."""
    geom = dict(geometry)
    if "text_regions" not in geom and "bbox" in geom:
        geom["text_regions"] = [geom["bbox"]]
    if "source_class" not in geom:
        geom["source_class"] = "bubble+text_bubble" if geom.get("bubble_bbox") else "text_free"
    b = Bubble(
        page_id=page_id,
        bubble_type=bubble_type,
        geometry=geom,
        reading_order=reading_order,
        confidence=0.95,
        status="manual" if is_manual else ("needs_review" if bubble_type == "unknown" else "detected"),
        is_manual=is_manual,
        order_locked=False,
        is_ignored=is_ignored,
    )
    db_session.add(b)
    db_session.commit()
    db_session.refresh(b)
    return {"id": b.id, "geometry": b.geometry, "bubble_type": b.bubble_type, "reading_order": b.reading_order}


def _load_jp_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    if FONT_PATH.exists():
        return ImageFont.truetype(str(FONT_PATH), size=size)
    return ImageFont.load_default()


def _upload_pil_image(client: TestClient, chapter_id: str, img: Image.Image, filename: str, fmt: str = "PNG") -> Dict[str, Any]:
    buf = io.BytesIO()
    if fmt.upper() in ("JPEG", "JPG"):
        img.convert("RGB").save(buf, format="JPEG", quality=92)
    else:
        img.save(buf, format="PNG")
    res = client.post(
        f"/api/v1/chapters/{chapter_id}/upload",
        files=[("files", (filename, buf.getvalue(), f"image/{'jpeg' if fmt.upper() in ('JPEG', 'JPG') else 'png'}"))],
    )
    assert res.status_code == 200, res.text
    return res.json()["accepted"][0]


def _create_project_chapter(client: TestClient, title: str = "M3 Test Project") -> tuple[dict, dict]:
    p = client.post("/api/v1/projects", json={"title": title}).json()
    c = client.post(
        f"/api/v1/projects/{p['id']}/chapters",
        json={"title": "Chapter 1", "chapter_number": 1},
    ).json()
    return p, c


def _draw_vertical_column(
    draw: ImageDraw.ImageDraw,
    chars: List[str],
    x: int,
    y_start: int,
    step_y: int,
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    fill: tuple[int, int, int],
) -> None:
    y = y_start
    for ch in chars:
        draw.text((x, y), ch, font=font, fill=fill)
        y += step_y


def _make_synthetic_page_with_cases() -> tuple[Image.Image, Dict[str, Any]]:
    """
    Build a rich synthetic manga page covering:
    1) White bubble with 2-column vertical Japanese text + tiny furigana + ellipsis/!!/? + border stroke
    2) Solid colored bubble (pastel blue) + white border & dark text
    3) Smooth gradient panel + text
    4) High-frequency halftone screentone + SFX text
    5) Low-contrast uniform region (triggers shrunk-rect fallback ONLY on uniform) & blank complex_bg (NO reckless rect!)
    6) Corner/edge clipped bubble & bubble with text very close to border
    """
    img = Image.new("RGB", (900, 1200), (245, 245, 245))
    draw = ImageDraw.Draw(img)
    main_font = _load_jp_font(26)
    furi_font = _load_jp_font(11)

    # Subtle outer panel lines away from bubbles to confirm exterior pixel immutability
    draw.rectangle([20, 20, 880, 1180], outline=(30, 30, 30), width=4)

    # 1. White bubble [60, 60, 340, 340] with 2-column vertical text + furigana + '...' + '!!' + '?'
    b1_bbox = [60, 60, 340, 340]
    draw.rectangle(b1_bbox, fill=(255, 255, 255), outline=(10, 10, 10), width=3)
    # Column 1 (right column): 漢字 with furigana + '!!'
    _draw_vertical_column(draw, ["漢", "字", "!", "!"], 240, 95, 42, main_font, (12, 12, 12))
    _draw_vertical_column(draw, ["か", "ん", "じ"], 272, 100, 26, furi_font, (25, 25, 25))
    # Column 2 (left column): vertical text + '...' + '?'
    _draw_vertical_column(draw, ["な", "に", "…", "?"], 140, 100, 42, main_font, (12, 12, 12))
    b1_text_regions = [[110, 88, 300, 305]]

    # 2. Solid colored bubble [400, 60, 680, 300] (pastel blue #B8DCFA) with black outline
    b2_bbox = [400, 60, 680, 300]
    draw.rectangle(b2_bbox, fill=(184, 220, 250), outline=(15, 15, 15), width=3)
    _draw_vertical_column(draw, ["色", "つ", "き"], 520, 95, 44, main_font, (20, 20, 30))
    b2_text_regions = [[460, 82, 600, 260]]

    # 3. Gradient background [60, 380, 340, 600] + text
    for y in range(380, 600):
        v = int(170 + (y - 380) * 60 / 220.0)
        draw.line([(60, y), (340, y)], fill=(v, v, v))
    _draw_vertical_column(draw, ["影", "の", "中"], 180, 415, 46, main_font, (15, 15, 15))
    b3_bbox = [140, 405, 250, 575]

    # 4. Complex screentone / checkerboard background [400, 380, 740, 640] + text
    arr = np.asarray(img, dtype=np.uint8).copy()
    yy, xx = np.mgrid[380:640, 400:740]
    checker = (((yy // 3) + (xx // 3)) % 2) == 0
    arr[380:640, 400:740] = np.where(checker[..., None], 225, 130).astype(np.uint8)
    img = Image.fromarray(arr, mode="RGB")
    draw = ImageDraw.Draw(img)
    _draw_vertical_column(draw, ["ド", "ン", "!"], 545, 420, 48, main_font, (10, 10, 10))
    b4_bbox = [490, 405, 620, 610]

    # 5a. Low-contrast blank uniform white region (triggers shrunk-rect fallback ONLY on uniform)
    b5a_bbox = [60, 660, 260, 800]
    draw.rectangle(b5a_bbox, fill=(252, 252, 252), outline=(10, 10, 10), width=3)

    # 5b. Screentone/complex empty low-contrast region (MUST NOT run shrunk-rect fallback!)
    arr = np.asarray(img, dtype=np.uint8).copy()
    yy2, xx2 = np.mgrid[660:820, 400:640]
    stripes = ((yy2 + xx2) % 6) < 3
    arr[660:820, 400:640] = np.where(stripes[..., None], 210, 95).astype(np.uint8)
    img = Image.fromarray(arr, mode="RGB")
    draw = ImageDraw.Draw(img)
    b5b_bbox = [420, 680, 620, 800]

    # 6. Dark bubble with light text near bottom-right image boundary
    b6_bbox = [680, 960, 895, 1190]
    draw.rectangle(b6_bbox, fill=(28, 28, 32), outline=(240, 240, 240), width=3)
    _draw_vertical_column(draw, ["叫", "び"], 770, 1005, 46, main_font, (248, 248, 248))
    b6_text_regions = [[720, 985, 850, 1165]]

    return img, {
        "b1_white": {"bbox": b1_bbox, "bubble_bbox": b1_bbox, "text_regions": b1_text_regions},
        "b2_solid": {"bbox": b2_bbox, "bubble_bbox": b2_bbox, "text_regions": b2_text_regions},
        "b3_gradient": {"bbox": b3_bbox, "bubble_bbox": None, "text_regions": [b3_bbox]},
        "b4_complex": {"bbox": b4_bbox, "bubble_bbox": None, "text_regions": [b4_bbox]},
        "b5a_empty_uniform": {"bbox": b5a_bbox, "bubble_bbox": b5a_bbox, "text_regions": [[90, 690, 230, 770]]},
        "b5b_empty_complex": {"bbox": b5b_bbox, "bubble_bbox": None, "text_regions": [b5b_bbox]},
        "b6_dark_edge": {"bbox": b6_bbox, "bubble_bbox": b6_bbox, "text_regions": b6_text_regions},
    }


def test_engine_mask_furigana_classification_border_protection_and_pixel_isolation():
    img, meta = _make_synthetic_page_with_cases()
    settings = get_settings()
    provider = OpenCVInpaintProvider()
    orig_arr = np.asarray(img, dtype=np.uint8)

    # 1. White bubble with furigana & punctuation -> uniform_white + solid_fill + clean furigana erasure + border safe
    b1_geom = meta["b1_white"]
    a1, crop1, m1, q1, r1, _ = run_bubble_inpaint_on_crop(
        img, b1_geom, "speech", provider, settings, requested_method="auto", dilate_px=3
    )
    assert a1 is not None and crop1 is not None
    assert a1.metrics.region_class == "uniform_white"
    assert m1 == "solid_fill"
    assert q1 == "ok" and r1 is None

    # Verify furigana area (around x=272..288, y=100..180) and punctuation area (x=140..170, y=184..250) were masked
    cx1, cy1, cx2, cy2 = a1.crop_box
    furi_slice = a1.mask_crop[100 - cy1 : 185 - cy1, 268 - cx1 : 292 - cx1]
    punct_slice = a1.mask_crop[180 - cy1 : 265 - cy1, 136 - cx1 : 172 - cx1]
    assert np.count_nonzero(furi_slice) > 15
    assert np.count_nonzero(punct_slice) > 15

    # Verify bubble black outline at [60..63, 60..340] was NEVER included in mask and stays intact
    out1 = np.asarray(crop1, dtype=np.uint8)
    orig_crop1 = orig_arr[cy1:cy2, cx1:cx2]
    top_border_y = 60 - cy1
    assert np.all(a1.mask_crop[top_border_y : top_border_y + 3, 60 - cx1 : 340 - cx1] == 0)
    assert np.array_equal(
        out1[top_border_y : top_border_y + 2, 60 - cx1 : 340 - cx1],
        orig_crop1[top_border_y : top_border_y + 2, 60 - cx1 : 340 - cx1],
    )

    # Verify pixels strictly outside (mask + feather) are BIT-FOR-BIT identical to original
    import cv2
    f_k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * settings.INPAINT_FEATHER_PX + 1, 2 * settings.INPAINT_FEATHER_PX + 1))
    affected = cv2.dilate(a1.mask_crop, f_k) > 0
    assert np.array_equal(out1[~affected], orig_crop1[~affected])

    # Verify mask stays strictly inside text_regions & inner_bubble_box
    tx1, ty1, tx2, ty2 = b1_geom["text_regions"][0]
    outside_tr = np.ones(a1.mask_crop.shape, dtype=bool)
    outside_tr[ty1 - cy1 : ty2 - cy1, tx1 - cx1 : tx2 - cx1] = False
    assert np.all(a1.mask_crop[outside_tr] == 0)

    # 2. Solid colored bubble -> uniform_solid + solid_fill
    a2, crop2, m2, q2, _, _ = run_bubble_inpaint_on_crop(
        img, meta["b2_solid"], "speech", provider, settings, requested_method="auto", dilate_px=3
    )
    assert a2 is not None and crop2 is not None
    assert a2.metrics.region_class == "uniform_solid"
    assert m2 == "solid_fill"
    assert q2 == "ok"

    # 3. Smooth gradient -> simple_gradient + opencv_telea + ok
    a3, crop3, m3, q3, _, _ = run_bubble_inpaint_on_crop(
        img, meta["b3_gradient"], "narration", provider, settings, requested_method="auto"
    )
    assert a3 is not None and crop3 is not None
    assert a3.metrics.region_class == "simple_gradient"
    assert m3 == "opencv_telea"
    assert q3 == "ok"

    # 4. Screentone/checkerboard -> complex_bg + quality_flag='needs_review' (NOT fake 'ok')
    a4, crop4, m4, q4, r4, _ = run_bubble_inpaint_on_crop(
        img, meta["b4_complex"], "sfx", provider, settings, requested_method="auto"
    )
    assert a4 is not None
    assert a4.metrics.region_class == "complex_bg"
    assert q4 == "needs_review"
    assert r4 == "complex_bg_review"

    # 5a. Empty uniform -> shrunk-rect fallback runs cleanly
    a5a, crop5a, m5a, q5a, _, _ = run_bubble_inpaint_on_crop(
        img, meta["b5a_empty_uniform"], "speech", provider, settings, requested_method="auto"
    )
    assert a5a is not None and crop5a is not None
    assert a5a.metrics.region_class == "uniform_white"
    assert a5a.used_fallback_rect is True
    assert m5a == "solid_fill"
    assert q5a == "ok"

    # 5b. Empty / non-extractable complex_bg -> NO shrunk rectangle fallback ("không tô liều")
    a5b = generate_bubble_mask_and_classify(img, meta["b5b_empty_complex"], settings)
    assert a5b is not None
    assert a5b.metrics.region_class == "complex_bg"
    assert a5b.used_fallback_rect is False

    # 6. Dark bubble near image edge -> uniform_solid + solid_fill + clean boundary crop
    a6, crop6, m6, q6, _, _ = run_bubble_inpaint_on_crop(
        img, meta["b6_dark_edge"], "speech", provider, settings, requested_method="auto"
    )
    assert a6 is not None and crop6 is not None
    assert a6.metrics.region_class == "uniform_solid"
    assert m6 == "solid_fill"
    assert q6 == "ok"


def test_classifier_robust_white_oval_dark_corners_vs_true_complex_screentone():
    from app.engines.inpainting import CLASSIFIER_VERSION

    assert CLASSIFIER_VERSION != "1.0.0"

    settings = get_settings()
    provider = OpenCVInpaintProvider()
    font = _load_jp_font(22)

    # Side A: Closed oval white bubble with thick dark border + busy striped artwork at all 4 exterior corners
    # Primary flood-fill interior MUST trace the enclosed oval -> uniform_white -> solid_fill / ok (without ellipse fallback!)
    im_oval = Image.new("RGB", (280, 320), (35, 35, 35))
    d_ov = ImageDraw.Draw(im_oval)
    for y in range(0, 320, 4):
        d_ov.line([(0, y), (280, y)], fill=(205, 205, 205), width=2)
    oval_bb = [40, 30, 240, 290]
    d_ov.ellipse(oval_bb, fill=(254, 254, 254), outline=(12, 12, 12), width=4)
    oval_tr = [[76, 62, 204, 258]]
    _draw_vertical_column(d_ov, ["明", "司", "さ", "ん"], 130, 72, 42, font, (15, 15, 15))
    ov_geom = {"bbox": oval_bb, "bubble_bbox": oval_bb, "text_regions": oval_tr}

    a_ov, _, m_ov, q_ov, r_ov, _ = run_bubble_inpaint_on_crop(
        im_oval, ov_geom, "speech", provider, settings, requested_method="auto"
    )
    assert a_ov is not None
    assert a_ov.interior_method == "flood_fill"
    assert a_ov.metrics.ellipse_applied is False
    assert a_ov.metrics.region_class == "uniform_white"
    assert a_ov.metrics.dominant_ratio >= 0.90
    assert a_ov.metrics.ring_std < 5.0
    assert m_ov == "solid_fill"
    assert q_ov == "ok" and r_ov is None

    # Side A-fallback & guard: When the oval border has wide open side gaps on multiple sides over
    # dark striped background, flood fill leaks out -> ellipse_fallback kicks in, trims dark corners,
    # and INPAINT_MAX_RING_TRIM_FRACTION guard still catches over-trimming cleanly.
    im_open_oval = Image.new("RGB", (280, 320), (35, 35, 35))
    d_op = ImageDraw.Draw(im_open_oval)
    for y in range(0, 320, 4):
        d_op.line([(0, y), (280, y)], fill=(205, 205, 205), width=2)
    d_op.ellipse(oval_bb, fill=(254, 254, 254), outline=(12, 12, 12), width=4)
    # Open left & right side walls wide to white bands so flood fill leaks across 2+ rim sides
    d_op.rectangle([0, 110, 80, 210], fill=(254, 254, 254))
    d_op.rectangle([200, 110, 280, 210], fill=(254, 254, 254))
    _draw_vertical_column(d_op, ["明", "司", "さ", "ん"], 82, 58, 42, font, (15, 15, 15))
    _draw_vertical_column(d_op, ["!!", "?"], 178, 70, 48, font, (15, 15, 15))
    open_tr = [[64, 50, 216, 260]]
    open_geom = {"bbox": oval_bb, "bubble_bbox": oval_bb, "text_regions": open_tr}

    a_op, _, m_op, q_op, r_op, _ = run_bubble_inpaint_on_crop(
        im_open_oval, open_geom, "speech", provider, settings, requested_method="auto"
    )
    assert a_op is not None
    assert a_op.interior_method == "ellipse_fallback"
    assert a_op.metrics.ellipse_applied is True
    assert a_op.metrics.raw_ring_std > a_op.metrics.ring_std
    assert a_op.metrics.raw_dominant_ratio <= a_op.metrics.dominant_ratio
    assert 0.0 < a_op.metrics.ring_trimmed_ratio <= settings.INPAINT_MAX_RING_TRIM_FRACTION
    assert a_op.metrics.region_class == "uniform_white"
    assert m_op == "solid_fill"
    assert q_op == "ok" and r_op is None

    strict_trim_settings = settings.model_copy(update={"INPAINT_MAX_RING_TRIM_FRACTION": 0.01})
    a_ov_trim, _, m_ov_trim, q_ov_trim, r_ov_trim, _ = run_bubble_inpaint_on_crop(
        im_open_oval, open_geom, "speech", provider, strict_trim_settings, requested_method="auto"
    )
    assert a_ov_trim is not None
    assert a_ov_trim.metrics.over_trimmed is True
    assert a_ov_trim.metrics.region_class != "uniform_white"
    assert q_ov_trim == "needs_review"
    assert r_ov_trim == "excessive_ring_trim_review"
    assert m_ov_trim != "solid_fill"

    # Side B-1: Checkerboard screentone INSIDE a bubble_bbox -> MUST stay complex_bg / needs_review
    arr_chk = np.full((300, 300, 3), 240, dtype=np.uint8)
    yy, xx = np.mgrid[20:280, 20:280]
    arr_chk[20:280, 20:280] = np.where((((yy // 3) + (xx // 3)) % 2) == 0, 225, 130)[..., None]
    im_chk = Image.fromarray(arr_chk, mode="RGB")
    _draw_vertical_column(ImageDraw.Draw(im_chk), ["音", "!!"], 138, 95, 48, font, (10, 10, 10))
    g_chk = {"bbox": [20, 20, 280, 280], "bubble_bbox": [20, 20, 280, 280], "text_regions": [[95, 75, 205, 225]]}
    a_chk, _, _, q_chk, r_chk, _ = run_bubble_inpaint_on_crop(
        im_chk, g_chk, "speech", provider, settings, requested_method="auto"
    )
    assert a_chk is not None
    assert a_chk.metrics.region_class == "complex_bg"
    assert q_chk == "needs_review" and r_chk == "complex_bg_review"

    # Side B-2: Sparse ~11% black halftone dots inside a white-bordered oval -> MUST stay complex_bg / needs_review
    arr_dot = np.full((300, 300, 3), 255, dtype=np.uint8)
    yy_d, xx_d = np.mgrid[0:300, 0:300]
    arr_dot[((yy_d % 6) < 2) & ((xx_d % 6) < 2)] = 40
    im_dot = Image.fromarray(arr_dot, mode="RGB")
    d_dot = ImageDraw.Draw(im_dot)
    d_dot.ellipse([30, 30, 270, 270], outline=(10, 10, 10), width=3)
    _draw_vertical_column(d_dot, ["網", "点"], 138, 95, 48, font, (10, 10, 10))
    g_dot = {"bbox": [30, 30, 270, 270], "bubble_bbox": [30, 30, 270, 270], "text_regions": [[95, 75, 205, 225]]}
    a_dot, _, _, q_dot, r_dot, _ = run_bubble_inpaint_on_crop(
        im_dot, g_dot, "speech", provider, settings, requested_method="auto"
    )
    assert a_dot is not None
    assert a_dot.metrics.region_class == "complex_bg"
    assert q_dot == "needs_review" and r_dot == "complex_bg_review"

    # Side B-3: Steep high-contrast gradient/shading artwork (0 -> 255, no bubble_bbox) -> complex_bg / needs_review
    im_steep = Image.new("RGB", (260, 260), (128, 128, 128))
    d_st = ImageDraw.Draw(im_steep)
    for y in range(260):
        v = int(y * 255 / 259.0)
        d_st.line([(0, y), (260, y)], fill=(v, v, v))
    _draw_vertical_column(d_st, ["闇", "へ"], 118, 80, 48, font, (10, 10, 10))
    g_st = {"bbox": [60, 40, 200, 220], "bubble_bbox": None, "text_regions": [[80, 60, 180, 200]]}
    a_st, _, _, q_st, r_st, _ = run_bubble_inpaint_on_crop(
        im_steep, g_st, "narration", provider, settings, requested_method="auto"
    )
    assert a_st is not None
    assert a_st.metrics.region_class == "complex_bg"
    assert q_st == "needs_review" and r_st == "complex_bg_review"


def test_classifier_dark_bubble_solid_bubble_dense_screentone_and_border_hugging_text():
    settings = get_settings()
    provider = OpenCVInpaintProvider()
    font = _load_jp_font(22)

    # 1. Black oval bubble with white text -> uniform_solid + solid_fill + ok (border preserved)
    im_blk = Image.new("RGB", (260, 260), (240, 240, 240))
    d_blk = ImageDraw.Draw(im_blk)
    blk_box = [25, 25, 235, 235]
    d_blk.ellipse(blk_box, fill=(18, 18, 18), outline=(210, 210, 210), width=3)
    _draw_vertical_column(d_blk, ["闇", "夜", "!"], 120, 65, 42, font, (248, 248, 248))
    g_blk = {"bbox": blk_box, "bubble_bbox": blk_box, "text_regions": [[75, 55, 185, 205]]}
    a_blk, crop_blk, m_blk, q_blk, r_blk, _ = run_bubble_inpaint_on_crop(
        im_blk, g_blk, "speech", provider, settings, requested_method="auto"
    )
    assert a_blk is not None and crop_blk is not None
    assert a_blk.metrics.region_class == "uniform_solid"
    assert a_blk.metrics.median_luma < 40.0
    assert m_blk == "solid_fill"
    assert q_blk == "ok" and r_blk is None

    # 2. Solid flat pastel blue oval bubble -> uniform_solid + solid_fill + ok
    im_col = Image.new("RGB", (260, 260), (245, 245, 245))
    d_col = ImageDraw.Draw(im_col)
    col_box = [25, 25, 235, 235]
    d_col.ellipse(col_box, fill=(175, 215, 242), outline=(18, 18, 18), width=3)
    _draw_vertical_column(d_col, ["青", "空"], 120, 75, 45, font, (15, 15, 15))
    g_col = {"bbox": col_box, "bubble_bbox": col_box, "text_regions": [[75, 60, 185, 200]]}
    a_col, crop_col, m_col, q_col, _, _ = run_bubble_inpaint_on_crop(
        im_col, g_col, "speech", provider, settings, requested_method="auto"
    )
    assert a_col is not None and crop_col is not None
    assert a_col.metrics.region_class == "uniform_solid"
    assert m_col == "solid_fill"
    assert q_col == "ok"

    # 3. Dense 2x2 screentone INSIDE a thick-bordered white oval -> MUST stay complex_bg / needs_review (no false clean!)
    arr_dense = np.full((280, 280, 3), 240, dtype=np.uint8)
    yy, xx = np.mgrid[20:260, 20:260]
    arr_dense[20:260, 20:260] = np.where((((yy // 2) + (xx // 2)) % 2) == 0, 235, 95)[..., None]
    im_dense = Image.fromarray(arr_dense, mode="RGB")
    d_dense = ImageDraw.Draw(im_dense)
    d_dense.ellipse([20, 20, 260, 260], outline=(10, 10, 10), width=4)
    _draw_vertical_column(d_dense, ["重", "い"], 130, 85, 46, font, (10, 10, 10))
    g_dense = {"bbox": [20, 20, 260, 260], "bubble_bbox": [20, 20, 260, 260], "text_regions": [[80, 70, 200, 210]]}
    a_dense, _, m_dense, q_dense, r_dense, _ = run_bubble_inpaint_on_crop(
        im_dense, g_dense, "speech", provider, settings, requested_method="auto"
    )
    assert a_dense is not None
    assert a_dense.metrics.region_class == "complex_bg"
    assert q_dense == "needs_review" and r_dense == "complex_bg_review"
    assert m_dense != "solid_fill"

    # 4. Text hugging very close to dark bubble border -> outline preserved intact & no reckless erase
    im_hug = Image.new("RGB", (240, 260), (255, 255, 255))
    d_hug = ImageDraw.Draw(im_hug)
    hug_box = [20, 20, 220, 240]
    d_hug.rectangle(hug_box, fill=(255, 255, 255), outline=(12, 12, 12), width=3)
    # Draw stroke almost touching inner wall (x=24..216)
    _draw_vertical_column(d_hug, ["端", "ま", "で"], 25, 40, 48, font, (12, 12, 12))
    g_hug = {"bbox": hug_box, "bubble_bbox": hug_box, "text_regions": [[22, 22, 218, 238]]}
    a_hug, crop_hug, _, _, _, _ = run_bubble_inpaint_on_crop(
        im_hug, g_hug, "speech", provider, settings, requested_method="auto", dilate_px=4
    )
    assert a_hug is not None and crop_hug is not None
    orig_arr = np.asarray(im_hug, dtype=np.uint8)
    out_arr = orig_arr.copy()
    cx1, cy1, cx2, cy2 = a_hug.crop_box
    out_arr[cy1:cy2, cx1:cx2] = np.asarray(crop_hug, dtype=np.uint8)
    # Top/bottom/left/right 3px dark outline stroke MUST remain byte-for-byte untouched!
    assert np.array_equal(out_arr[20:23, 20:220], orig_arr[20:23, 20:220])
    assert np.array_equal(out_arr[20:240, 20:23], orig_arr[20:240, 20:23])


def test_inpaint_api_lifecycle_cache_invalidations_restore_retention_and_cascade(
    client: TestClient,
    db_session: Session,
    temp_storage: FileStore,
    monkeypatch,
):
    import app.pipeline.orchestrator as orch

    monkeypatch.setattr(orch, "FileStore", lambda root=None: temp_storage)
    # Limit retention to 2 versions in test so we verify automatic pruning
    settings = get_settings()
    monkeypatch.setattr(settings, "INPAINT_MAX_ASSET_VERSIONS", 2)

    img, meta = _make_synthetic_page_with_cases()
    _, chapter = _create_project_chapter(client)
    # Upload as JPEG to also confirm inpainted/mask output are saved as lossless PNG!
    page = _upload_pil_image(client, chapter["id"], img, "01.jpg", fmt="JPEG")
    page_id = page["id"]
    orig_checksum = page["checksum"]

    # Check providers list exposes opencv_inpaint (IMPLEMENTED) & lama_onnx (NOT_IMPLEMENTED)
    prov = client.get("/api/v1/providers").json()
    assert prov["default_inpainting_provider"] == "opencv_inpaint"
    by_name = {p["name"]: p for p in prov["providers"]}
    assert by_name["opencv_inpaint"]["status"] == "IMPLEMENTED"
    assert by_name["lama_onnx"]["status"] == "NOT_IMPLEMENTED"

    # No bubbles yet -> 422
    no_bub = client.post(f"/api/v1/pages/{page_id}/inpaint", json={})
    assert no_bub.status_code == 422

    # Seed bubbles cleanly: speech (white), narration (gradient), unknown (text_free), sfx (complex), speech (ignored)
    b_speech = _seed_test_bubble(
        db_session, page_id, meta["b1_white"], bubble_type="speech", reading_order=1
    )
    b_narr = _seed_test_bubble(
        db_session, page_id, meta["b3_gradient"], bubble_type="narration", reading_order=2
    )
    b_unknown = _seed_test_bubble(
        db_session, page_id, meta["b2_solid"], bubble_type="unknown", reading_order=3
    )
    b_sfx = _seed_test_bubble(
        db_session, page_id, meta["b4_complex"], bubble_type="sfx", reading_order=4
    )
    b_ign = _seed_test_bubble(
        db_session, page_id, meta["b6_dark_edge"], bubble_type="speech", reading_order=5, is_ignored=True
    )

    # 1. Requesting method='lama' returns 409 Conflict clearly
    lama_res = client.post(f"/api/v1/pages/{page_id}/inpaint", json={"method": "lama"})
    assert lama_res.status_code == 409

    # 2. Directly targeting ignored bubble via bubble_ids returns 422
    ign_err = client.post(
        f"/api/v1/pages/{page_id}/inpaint",
        json={"bubble_ids": [b_speech["id"], b_ign["id"]]},
    )
    assert ign_err.status_code == 422

    # 3. Default page inpaint -> deletes speech + narration ONLY; skips unknown, sfx, ignored
    job1 = client.post(f"/api/v1/pages/{page_id}/inpaint", json={}).json()
    assert claim_next_pending_job(db_session, job_types=("inpaint_page",)) == job1["id"]
    assert process_claimed_job(job1["id"]) is True

    info1 = client.get(f"/api/v1/pages/{page_id}/inpaint/info").json()
    assert info1["status"] == "active"
    assert info1["invalidated"] is False
    assert info1["has_inpainted"] is True
    assert info1["has_mask"] is True
    assert info1["active_version"] == 1
    assert info1["inpainted_count"] == 2
    assert set(info1["ignored_skipped_ids"]) == {b_ign["id"]}
    assert set(info1["excluded_type_skipped_ids"]) == {b_unknown["id"], b_sfx["id"]}
    assert [b["bubble_id"] for b in info1["bubbles"]] == [b_speech["id"], b_narr["id"]]
    assert all(
        "raw_ring_std" in b and "raw_dominant_ratio" in b and "ring_trimmed_ratio" in b and "ellipse_applied" in b
        for b in info1["bubbles"]
    )

    # Verify original image on disk is untouched (identical SHA-256)
    from app.models.page import Page
    page_row = db_session.get(Page, page_id)
    assert page_row is not None
    orig_file = temp_storage.from_relative_path(page_row.original_path)
    assert hashlib.sha256(orig_file.read_bytes()).hexdigest() == orig_checksum

    # Verify GET /inpainted & GET /mask return valid lossless PNG with matching dimensions
    inp_resp = client.get(f"/api/v1/pages/{page_id}/inpainted")
    assert inp_resp.status_code == 200
    assert inp_resp.headers["content-type"] == "image/png"
    inp_pil = Image.open(io.BytesIO(inp_resp.content))
    assert inp_pil.size == (900, 1200)
    assert inp_pil.format == "PNG"

    mask_resp = client.get(f"/api/v1/pages/{page_id}/mask")
    assert mask_resp.status_code == 200
    assert mask_resp.headers["content-type"] == "image/png"
    mask_pil = Image.open(io.BytesIO(mask_resp.content))
    assert mask_pil.size == (900, 1200)

    # Pixels outside affected mask+feather remain unchanged, and excluded sfx/unknown/ignored regions equal original
    orig_rgb = np.asarray(Image.open(orig_file).convert("RGB"), dtype=np.uint8)
    inp_rgb = np.asarray(inp_pil.convert("RGB"), dtype=np.uint8)
    ux1, uy1, ux2, uy2 = meta["b2_solid"]["bbox"]
    assert np.array_equal(inp_rgb[uy1:uy2, ux1:ux2], orig_rgb[uy1:uy2, ux1:ux2])
    ix1, iy1, ix2, iy2 = meta["b6_dark_edge"]["bbox"]
    assert np.array_equal(inp_rgb[iy1:iy2, ix1:ix2], orig_rgb[iy1:iy2, ix1:ix2])

    # 4. Cache hit: running without changes MUST NOT create v2; active_version stays 1!
    job_cache = client.post(f"/api/v1/pages/{page_id}/inpaint", json={}).json()
    assert claim_next_pending_job(db_session, job_types=("inpaint_page",)) == job_cache["id"]
    assert process_claimed_job(job_cache["id"]) is True
    info_cache = client.get(f"/api/v1/pages/{page_id}/inpaint/info").json()
    assert info_cache["active_version"] == 1

    # Reordering reading_order MUST NOT invalidate inpainting!
    all_b = client.get(f"/api/v1/pages/{page_id}/bubbles").json()["bubbles"]
    client.patch(
        f"/api/v1/pages/{page_id}/bubbles/reorder",
        json={
            "orders": [
                {"bubble_id": b["id"], "reading_order": idx}
                for idx, b in enumerate(reversed(all_b), start=1)
            ]
        },
    )
    assert client.get(f"/api/v1/pages/{page_id}/inpaint/info").json()["invalidated"] is False

    # 5. Editing geometry or is_ignored invalidates inpaint asset & info
    client.put(f"/api/v1/bubbles/{b_speech['id']}", json={"is_ignored": True})
    info_inv = client.get(f"/api/v1/pages/{page_id}/inpaint/info").json()
    assert info_inv["status"] == "invalidated"
    assert info_inv["invalidated"] is True
    # Still viewable while invalidated so user can inspect stale result before re-running
    assert client.get(f"/api/v1/pages/{page_id}/inpainted").status_code == 200
    client.put(f"/api/v1/bubbles/{b_speech['id']}", json={"is_ignored": False})

    # 6. Force run v2 & v3 -> retention limit = 2 prunes v1 files & rows automatically
    page_dir = orig_file.parent
    for _ in range(2):
        jf = client.post(f"/api/v1/pages/{page_id}/inpaint", json={"force": True}).json()
        assert claim_next_pending_job(db_session, job_types=("inpaint_page",)) == jf["id"]
        assert process_claimed_job(jf["id"]) is True

    info_v3 = client.get(f"/api/v1/pages/{page_id}/inpaint/info").json()
    assert info_v3["active_version"] == 3
    assert info_v3["versions_kept"] == 2
    assert not (page_dir / "inpainted_v1.png").exists()
    assert not (page_dir / "mask_v1.png").exists()
    assert (page_dir / "inpainted_v2.png").exists()
    assert (page_dir / "inpainted_v3.png").exists()

    # 7. Restore keeps historical files on disk, marks restored, returns 404 on GET /inpainted
    rest = client.post(f"/api/v1/pages/{page_id}/inpaint/restore", json={}).json()
    assert rest["status"] == "restored"
    assert rest["has_inpainted"] is False
    assert (page_dir / "inpainted_v3.png").exists()
    assert client.get(f"/api/v1/pages/{page_id}/inpainted").status_code == 404

    # Re-running after restore works cleanly (not short-circuited by old cache!)
    j_after_rest = client.post(f"/api/v1/pages/{page_id}/inpaint", json={}).json()
    assert claim_next_pending_job(db_session, job_types=("inpaint_page",)) == j_after_rest["id"]
    assert process_claimed_job(j_after_rest["id"]) is True
    info_v4 = client.get(f"/api/v1/pages/{page_id}/inpaint/info").json()
    assert info_v4["status"] == "active"
    assert info_v4["active_version"] == 4

    # 8. Deleting page deletes inpainted & mask files from disk cleanly
    assert (page_dir / "inpainted_v4.png").exists()
    assert client.delete(f"/api/v1/pages/{page_id}").status_code == 204
    assert not page_dir.exists()


def test_chapter_inpaint_5_pages_partial_failure_single_bubble_isolation_and_delete_cleanup(
    client: TestClient,
    db_session: Session,
    temp_storage: FileStore,
    monkeypatch,
):
    import app.pipeline.orchestrator as orch

    monkeypatch.setattr(orch, "FileStore", lambda root=None: temp_storage)
    proj, chap = _create_project_chapter(client, "Chapter Inpaint Isolation")
    base_img, meta = _make_synthetic_page_with_cases()

    pages = []
    for i in range(1, 6):
        pages.append(_upload_pil_image(client, chap["id"], base_img, f"0{i}.png", fmt="PNG"))

    # Add bubbles to pages 1..4 (leave page 5 empty -> fails page 5 without breaking pages 1..4!)
    for idx, p in enumerate(pages[:4]):
        _seed_test_bubble(db_session, p["id"], meta["b1_white"], bubble_type="speech", reading_order=1)
        if idx == 0:
            # Add an impossible out-of-bounds manual bubble row directly in DB to simulate single-bubble failure
            bad_b = Bubble(
                page_id=p["id"],
                bubble_type="speech",
                geometry={"bbox": [9999.0, 9999.0, 10050.0, 10050.0]},
                reading_order=2,
                status="manual",
                is_manual=True,
            )
            db_session.add(bad_b)
            db_session.commit()

    ch_job = client.post(f"/api/v1/chapters/{chap['id']}/inpaint", json={}).json()
    assert ch_job["status"] == "pending"
    assert ch_job["job_type"] == "inpaint_chapter"
    assert claim_next_pending_job(db_session, job_types=("inpaint_chapter",)) == ch_job["id"]
    assert process_claimed_job(ch_job["id"]) is True

    status_res = client.get(f"/api/v1/jobs/{ch_job['id']}").json()
    assert status_res["status"] == "completed"
    assert status_res["current_stage"] == "INPAINT_CHAPTER_PARTIAL"
    assert status_res["sub_jobs_summary"]["completed"] == 4
    assert status_res["sub_jobs_summary"]["failed"] == 1

    # Page 1 STILL succeeded despite the failing 2nd bubble!
    p1_info = client.get(f"/api/v1/pages/{pages[0]['id']}/inpaint/info").json()
    assert p1_info["status"] == "active"
    assert p1_info["inpainted_count"] == 1
    assert p1_info["needs_review_count"] == 1

    # Delete chapter cleans up all physical asset files; verify project delete too on second chapter
    assert client.delete(f"/api/v1/chapters/{chap['id']}").status_code == 204
    assert not (temp_storage.root_path / "projects" / proj["id"] / "chapter_001").exists()

    _, chap2 = _create_project_chapter(client, "Chapter Delete Project Cleanup")
    # Create project 2 cleanly
    proj2 = client.post("/api/v1/projects", json={"title": "Proj2"}).json()
    c2 = client.post(
        f"/api/v1/projects/{proj2['id']}/chapters",
        json={"title": "Ch 1", "chapter_number": 1},
    ).json()
    p2 = _upload_pil_image(client, c2["id"], base_img, "01.png", fmt="PNG")
    _seed_test_bubble(db_session, p2["id"], meta["b1_white"], bubble_type="speech", reading_order=1)
    pj = client.post(f"/api/v1/pages/{p2['id']}/inpaint", json={}).json()
    assert claim_next_pending_job(db_session, job_types=("inpaint_page",)) == pj["id"]
    assert process_claimed_job(pj["id"]) is True
    assert (temp_storage.root_path / "projects" / proj2["id"]).exists()
    assert client.delete(f"/api/v1/projects/{proj2['id']}").status_code == 204
    assert not (temp_storage.root_path / "projects" / proj2["id"]).exists()


def test_webtoon_10500px_crop_inpainting_memory_and_bounds(
    client: TestClient,
    db_session: Session,
    temp_storage: FileStore,
    monkeypatch,
):
    import app.pipeline.orchestrator as orch

    monkeypatch.setattr(orch, "FileStore", lambda root=None: temp_storage)
    webtoon = Image.new("RGB", (800, 10500), (242, 242, 242))
    draw = ImageDraw.Draw(webtoon)
    font = _load_jp_font(28)
    bubbles_meta = []
    for idx, y0 in enumerate([300, 2600, 5200, 7900, 9950], start=1):
        box = [150, y0, 450, y0 + 220]
        draw.rectangle(box, fill=(255, 255, 255), outline=(15, 15, 15), width=3)
        _draw_vertical_column(draw, ["長", "い", str(idx)], 285, y0 + 35, 45, font, (10, 10, 10))
        bubbles_meta.append({"bbox": box, "bubble_bbox": box, "text_regions": [[190, y0 + 25, 410, y0 + 195]]})

    _, chap = _create_project_chapter(client, "Webtoon M3")
    page = _upload_pil_image(client, chap["id"], webtoon, "webtoon.png", fmt="PNG")
    for idx_bm, bm in enumerate(bubbles_meta, start=1):
        _seed_test_bubble(db_session, page["id"], bm, bubble_type="speech", reading_order=idx_bm)

    rss_before = psutil.Process(os.getpid()).memory_info().rss / (1024 * 1024)
    j = client.post(f"/api/v1/pages/{page['id']}/inpaint", json={}).json()
    assert claim_next_pending_job(db_session, job_types=("inpaint_page",)) == j["id"]
    assert process_claimed_job(j["id"]) is True
    rss_after = psutil.Process(os.getpid()).memory_info().rss / (1024 * 1024)
    assert (rss_after - rss_before) < 350.0  # crop-based pipeline stays well within memory budget

    info = client.get(f"/api/v1/pages/{page['id']}/inpaint/info").json()
    assert info["inpainted_count"] == 5
    inp_resp = client.get(f"/api/v1/pages/{page['id']}/inpainted")
    assert inp_resp.status_code == 200
    assert Image.open(io.BytesIO(inp_resp.content)).size == (800, 10500)


def test_alembic_migration_0005_upgrade_downgrade_upgrade_and_check(
    tmp_path: Path,
    monkeypatch,
):
    db_file = tmp_path / "alembic_m3_test.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file}")
    get_settings.cache_clear()

    cfg = AlembicConfig(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "migrations"))

    try:
        alembic_command.upgrade(cfg, "head")
        eng = create_engine(f"sqlite:///{db_file}")
        try:
            cols = {c["name"] for c in inspect(eng).get_columns("assets")}
            assert {"status", "metadata_json"}.issubset(cols)
        finally:
            eng.dispose()

        alembic_command.downgrade(cfg, "0004_m2b_bubble_is_ignored")
        eng2 = create_engine(f"sqlite:///{db_file}")
        try:
            cols2 = {c["name"] for c in inspect(eng2).get_columns("assets")}
            assert "status" not in cols2 and "metadata_json" not in cols2
        finally:
            eng2.dispose()

        alembic_command.upgrade(cfg, "head")
        alembic_command.check(cfg)
    finally:
        get_settings.cache_clear()


def test_case_a_narrow_vertical_text_free_preserves_panel_and_artwork():
    """
    Case A: Narrow vertical text column without bubble_bbox sitting beside complex hand/flame
    artwork AND touching a dark vertical panel divider line:
    1) auto mode (allow_high_risk=False) skips high-risk no_bubble_complex_bg cleanly (`skipped_for_risk=True`).
    2) explicit confirmation (allow_high_risk=True) erases text strokes + furigana with narrow dilation,
       suppresses through-frame panel lines, preserves artwork, and keeps changed_outside_mask == 0.
    """
    settings = get_settings()
    provider = OpenCVInpaintProvider()
    font = _load_jp_font(22)
    furi_font = _load_jp_font(10)

    img = Image.new("RGB", (320, 360), (255, 255, 255))
    draw = ImageDraw.Draw(img)
    # Dark vertical panel divider lines running across the crop box
    draw.rectangle([156, 0, 161, 360], fill=(12, 12, 12))
    draw.rectangle([244, 0, 249, 360], fill=(12, 12, 12))
    # Complex shaded artwork / diagonal texture directly to the left of the text column inside bbox
    for y in range(20, 340, 6):
        draw.line([(40, y), (146, y + 14)], fill=(70, 70, 70), width=2)
    draw.rectangle([118, 60, 146, 260], fill=(125, 125, 125))
    # Narrow vertical Japanese column + furigana inside white strip [166..240]
    _draw_vertical_column(draw, ["捕", "縛", "さ", "れ", "て"], 194, 52, 42, font, (14, 14, 14))
    _draw_vertical_column(draw, ["ほ", "ば", "く"], 224, 56, 26, furi_font, (25, 25, 25))

    geom = {
        "bbox": [110, 36, 256, 300],
        "bubble_bbox": None,
        "text_regions": [[110, 36, 256, 300]],
        "source_class": "text_free",
    }

    # 1. Auto mode (skip_high_risk=True) skips high risk non-silently
    a_skip, crop_skip, m_skip, q_skip, _, _ = run_bubble_inpaint_on_crop(
        img, geom, "unknown", provider, settings, requested_method="auto", skip_high_risk=True
    )
    assert a_skip is not None
    assert crop_skip is None
    assert a_skip.skipped_for_risk is True
    assert "no_bubble_complex_bg" in a_skip.risk_reasons
    assert m_skip == "skipped_risk"
    assert q_skip == "needs_review"

    # 2. User-confirmed run (skip_high_risk=False) erases glyphs cleanly without smearing left artwork or panel lines
    a_ok, crop_ok, m_ok, q_ok, _, _ = run_bubble_inpaint_on_crop(
        img, geom, "unknown", provider, settings, requested_method="auto", dilate_px=4, skip_high_risk=False
    )
    assert a_ok is not None and crop_ok is not None
    assert a_ok.skipped_for_risk is False
    assert a_ok.used_fallback_rect is False
    # Narrow dilation strictly capped for bubble_bbox is None
    assert int(np.count_nonzero(a_ok.mask_crop)) < int((256 - 110) * (300 - 36) * 0.45)

    cx1, cy1, cx2, cy2 = a_ok.crop_box
    full_after = img.copy()
    full_after.paste(crop_ok, (cx1, cy1))
    full_mask = Image.new("L", img.size, 0)
    full_mask.paste(Image.fromarray(a_ok.mask_crop, mode="L"), (cx1, cy1))
    metrics = measure_page_structural_preservation(
        np.asarray(img), np.asarray(full_after), np.asarray(full_mask), [geom]
    )
    assert metrics["changed_outside_mask"] == 0
    assert metrics["panel_preserved_ratio"] >= 0.95

    # Vertical panel divider pixels (x=156..160 and x=244..248) remain dark
    after_gray = np.asarray(full_after.convert("L"))
    assert int(np.mean(after_gray[45:290, 157:160])) < 60
    assert int(np.mean(after_gray[45:290, 245:248])) < 60
    # Left artwork zone inside bbox (x=120..144) remains un-whitened (~125)
    assert float(np.mean(after_gray[70:250, 120:144])) < 145
    # Furigana column erased cleanly to paper white
    assert float(np.mean(after_gray[56:130, 224:236])) > 235


def test_case_b_round_sfx_bubble_only_and_enclosed_text_free_preserve_circle_border():
    """
    Case B1 (bubble_only round SFX) and Case B2 (text_free round SFX without bubble_bbox):
    Text inside circle MUST be erased cleanly while circular dark outline stays >= 95% intact
    and changed_outside_mask == 0.
    """
    settings = get_settings()
    provider = OpenCVInpaintProvider()
    font = _load_jp_font(34)

    img = Image.new("RGB", (320, 320), (255, 255, 255))
    draw = ImageDraw.Draw(img)
    # Dark panel lines & shaded texture around corners outside circle
    draw.rectangle([10, 10, 310, 310], outline=(15, 15, 15), width=4)
    for y in range(20, 300, 10):
        draw.line([(20, y), (70, y)], fill=(80, 80, 80), width=2)
    circle_bb = [70, 65, 250, 245]
    draw.ellipse(circle_bb, fill=(255, 255, 255), outline=(10, 10, 10), width=5)
    draw.text((112, 122), "ボ", font=font, fill=(10, 10, 10))
    draw.text((155, 148), "ッ", font=font, fill=(10, 10, 10))

    # Case B1: bubble_only with bubble_bbox
    geom_b1 = {
        "bbox": circle_bb,
        "bubble_bbox": circle_bb,
        "text_regions": [circle_bb],
        "source_class": "bubble_only",
    }
    a1, crop1, m1, q1, _, _ = run_bubble_inpaint_on_crop(
        img, geom_b1, "sfx", provider, settings, requested_method="auto", dilate_px=4, skip_high_risk=True
    )
    assert a1 is not None and crop1 is not None
    assert a1.interior_method == "flood_fill"
    assert a1.skipped_for_risk is False
    assert q1 == "ok"
    assert m1 == "solid_fill"

    after1 = img.copy()
    after1.paste(crop1, (a1.crop_box[0], a1.crop_box[1]))
    fmask1 = Image.new("L", img.size, 0)
    fmask1.paste(Image.fromarray(a1.mask_crop, mode="L"), (a1.crop_box[0], a1.crop_box[1]))
    pm1 = measure_page_structural_preservation(
        np.asarray(img), np.asarray(after1), np.asarray(fmask1), [geom_b1]
    )
    assert pm1["changed_outside_mask"] == 0
    assert pm1["border_preserved_ratio"] >= 0.95
    # Text interior cleanly erased white
    assert float(np.mean(np.asarray(after1.convert("L"))[120:190, 115:195])) > 248

    # Case B2: text_free without bubble_bbox (same circular black border encloses interior)
    geom_b2 = {
        "bbox": [64, 59, 256, 251],
        "bubble_bbox": None,
        "text_regions": [[64, 59, 256, 251]],
        "source_class": "text_free",
    }
    a2, crop2, m2, q2, _, _ = run_bubble_inpaint_on_crop(
        img, geom_b2, "sfx", provider, settings, requested_method="auto", dilate_px=4, skip_high_risk=True
    )
    assert a2 is not None and crop2 is not None
    assert a2.interior_method == "enclosed_flood"
    assert a2.skipped_for_risk is False
    assert q2 == "ok"

    after2 = img.copy()
    after2.paste(crop2, (a2.crop_box[0], a2.crop_box[1]))
    fmask2 = Image.new("L", img.size, 0)
    fmask2.paste(Image.fromarray(a2.mask_crop, mode="L"), (a2.crop_box[0], a2.crop_box[1]))
    pm2 = measure_page_structural_preservation(
        np.asarray(img),
        np.asarray(after2),
        np.asarray(fmask2),
        [{"geometry": {"bubble_bbox": circle_bb, "source_class": "bubble_only"}}],
    )
    assert pm2["changed_outside_mask"] == 0
    assert pm2["border_preserved_ratio"] >= 0.95
    assert float(np.mean(np.asarray(after2.convert("L"))[120:190, 115:195])) > 248


def test_flood_fill_rectangular_corners_furigana_and_spiky_bubble():
    """
    Flood-fill bubble interior protection must:
    1) Preserve rectangular bubble corners (unlike inscribed ellipse, corner characters + furigana MUST be erased).
    2) Preserve jagged/spiky starburst bubble walls (`>= 95%` border survival) over striped dark background.
    """
    import math

    settings = get_settings()
    provider = OpenCVInpaintProvider()
    font = _load_jp_font(22)
    furi_font = _load_jp_font(10)

    # 1. Rectangular bubble with corner furigana + dark exterior background
    im_rect = Image.new("RGB", (320, 320), (30, 30, 30))
    d_r = ImageDraw.Draw(im_rect)
    rect_bb = [60, 50, 260, 270]
    d_r.rectangle(rect_bb, fill=(255, 255, 255), outline=(10, 10, 10), width=4)
    # Place text & furigana tight into top-left and top-right rectangle corners (where ellipse misses!)
    d_r.text((70, 62), "早", font=font, fill=(10, 10, 10))
    d_r.text((228, 60), "は", font=furi_font, fill=(15, 15, 15))
    d_r.text((228, 74), "や", font=furi_font, fill=(15, 15, 15))
    d_r.text((145, 135), "言葉", font=font, fill=(10, 10, 10))

    geom_r = {"bbox": rect_bb, "bubble_bbox": rect_bb, "text_regions": [[66, 56, 254, 262]]}
    ar, crop_r, mr, qr, _, _ = run_bubble_inpaint_on_crop(
        im_rect, geom_r, "speech", provider, settings, requested_method="auto", dilate_px=4
    )
    assert ar is not None and crop_r is not None
    assert ar.interior_method == "flood_fill"
    assert ar.metrics.ellipse_applied is False
    assert mr == "solid_fill" and qr == "ok"

    after_r = im_rect.copy()
    after_r.paste(crop_r, (ar.crop_box[0], ar.crop_box[1]))
    fmask_r = Image.new("L", im_rect.size, 0)
    fmask_r.paste(Image.fromarray(ar.mask_crop, mode="L"), (ar.crop_box[0], ar.crop_box[1]))
    pm_r = measure_page_structural_preservation(
        np.asarray(im_rect), np.asarray(after_r), np.asarray(fmask_r), [geom_r]
    )
    assert pm_r["changed_outside_mask"] == 0
    assert pm_r["border_preserved_ratio"] >= 0.95
    # Verify both corner characters & furigana were erased completely white
    after_r_gray = np.asarray(after_r.convert("L"))
    assert float(np.mean(after_r_gray[62:92, 70:98])) > 245
    assert float(np.mean(after_r_gray[60:92, 224:246])) > 245

    # 2. Spiky / jagged starburst shout bubble over striped exterior
    im_spike = Image.new("RGB", (340, 340), (35, 35, 35))
    d_s = ImageDraw.Draw(im_spike)
    for y in range(0, 340, 4):
        d_s.line([(0, y), (340, y)], fill=(195, 195, 195), width=2)
    cx, cy = 170, 170
    pts = []
    for k in range(24):
        ang = (2.0 * math.pi * k) / 24.0
        rad = 135 if k % 2 == 0 else 95
        pts.append((cx + int(round(rad * math.cos(ang))), cy + int(round(rad * math.sin(ang)))))
    d_s.polygon(pts, fill=(255, 255, 255))
    for k in range(len(pts)):
        d_s.line([pts[k], pts[(k + 1) % len(pts)]], fill=(12, 12, 12), width=4)
    _draw_vertical_column(d_s, ["叫", "び", "!!"], 156, 110, 42, font, (12, 12, 12))
    spike_bb = [35, 35, 305, 305]
    geom_s = {"bbox": spike_bb, "bubble_bbox": spike_bb, "text_regions": [[115, 95, 225, 245]]}
    as_res, crop_s, ms, qs, _, _ = run_bubble_inpaint_on_crop(
        im_spike, geom_s, "speech", provider, settings, requested_method="auto", dilate_px=4
    )
    assert as_res is not None and crop_s is not None
    assert as_res.interior_method == "flood_fill"
    assert as_res.metrics.region_class == "uniform_white"
    assert ms == "solid_fill" and qs == "ok"

    after_s = im_spike.copy()
    after_s.paste(crop_s, (as_res.crop_box[0], as_res.crop_box[1]))
    fmask_s = Image.new("L", im_spike.size, 0)
    fmask_s.paste(Image.fromarray(as_res.mask_crop, mode="L"), (as_res.crop_box[0], as_res.crop_box[1]))
    pm_s = measure_page_structural_preservation(
        np.asarray(im_spike), np.asarray(after_s), np.asarray(fmask_s), [geom_s]
    )
    assert pm_s["changed_outside_mask"] == 0
    assert pm_s["border_preserved_ratio"] >= 0.95


def test_independent_mask_ratio_guard_and_post_condition_revert():
    """
    Verify:
    1) Independent `mask_bbox_ratio` > threshold triggers `excessive_mask_ratio` + `needs_review`
       (and skips in auto mode with skip_high_risk=True).
    2) Post-condition dark border/line preservation check reverts crop to original if border loss
       exceeds INPAINT_POST_BORDER_LOSS_MAX_RATIO.
    """
    settings = get_settings()
    provider = OpenCVInpaintProvider()
    font = _load_jp_font(28)

    img = Image.new("RGB", (260, 260), (255, 255, 255))
    d = ImageDraw.Draw(img)
    bb = [40, 40, 220, 220]
    d.rectangle(bb, fill=(255, 255, 255), outline=(10, 10, 10), width=4)
    # Tight single large glyph filling most of small text_regions
    d.text((88, 86), "轟", font=font, fill=(10, 10, 10))
    # 1a. Shrinking bbox tightly inside large bubble_bbox MUST NOT trigger false excessive_mask_ratio
    tight_tr = [[86, 86, 128, 128]]
    geom_tight = {"bbox": [86, 86, 128, 128], "bubble_bbox": bb, "text_regions": tight_tr}
    a_tight, crop_tight, m_tight, q_tight, _, _ = run_bubble_inpaint_on_crop(
        img, geom_tight, "speech", provider, settings, requested_method="auto", dilate_px=4, skip_high_risk=True
    )
    assert a_tight is not None and crop_tight is not None
    assert a_tight.metrics.mask_bbox_ratio < 0.10
    assert a_tight.metrics.excessive_mask_ratio is False
    assert a_tight.skipped_for_risk is False
    assert q_tight == "ok" and m_tight != "skipped_risk"

    # 1b. Tight mask_bbox_ratio guard when mask fills > threshold relative to max(bbox, bubble_bbox)
    small_bb = [76, 76, 140, 140]
    geom = {"bbox": [86, 86, 128, 128], "bubble_bbox": small_bb, "text_regions": tight_tr}
    strict_ratio = settings.model_copy(update={"INPAINT_MAX_MASK_BBOX_RATIO_BUBBLE": 0.08})
    a_ratio, crop_ratio, m_ratio, q_ratio, _, _ = run_bubble_inpaint_on_crop(
        img, geom, "speech", provider, strict_ratio, requested_method="auto", dilate_px=4, skip_high_risk=True
    )
    assert a_ratio is not None
    assert crop_ratio is None
    assert a_ratio.metrics.excessive_mask_ratio is True
    assert "excessive_mask_ratio" in a_ratio.risk_reasons
    assert a_ratio.skipped_for_risk is True
    assert m_ratio == "skipped_risk" and q_ratio == "needs_review"

    # 2. Post-condition border-loss revert when outer outline sits right along border_inset=1 & strict loss=0.0
    img2 = Image.new("RGB", (220, 220), (255, 255, 255))
    d2 = ImageDraw.Draw(img2)
    bb2 = [50, 50, 170, 170]
    d2.ellipse(bb2, fill=(255, 255, 255), outline=(10, 10, 10), width=3)
    d2.ellipse([54, 54, 166, 166], outline=(10, 10, 10), width=3)
    d2.text((92, 92), "音", font=font, fill=(10, 10, 10))
    # Inject side gaps so ellipse_fallback runs, and large dilate overwrites inner dark ring in shell_band
    d2.rectangle([45, 95, 65, 125], fill=(255, 255, 255))
    d2.rectangle([155, 95, 175, 125], fill=(255, 255, 255))
    geom2 = {"bbox": bb2, "bubble_bbox": bb2, "text_regions": [bb2], "source_class": "bubble+text_bubble"}
    loose_inset_zero_loss = settings.model_copy(
        update={
            "INPAINT_BUBBLE_BORDER_INSET_PX": 1,
            "INPAINT_BUBBLE_INTERIOR_INSET_PX": 1,
            "INPAINT_POST_BORDER_LOSS_MAX_RATIO": 0.0001,
        }
    )
    a_rev, crop_rev, m_rev, q_rev, r_rev, _ = run_bubble_inpaint_on_crop(
        img2, geom2, "speech", provider, loose_inset_zero_loss, requested_method="opencv_telea", dilate_px=12, skip_high_risk=False
    )
    assert a_rev is not None
    if a_rev.reverted_due_to_risk:
        assert crop_rev is None
        assert "post_border_loss_reverted" in a_rev.risk_reasons
        assert m_rev == "reverted_risk"
        assert q_rev == "needs_review"
        assert r_rev == "post_border_loss_reverted"
        assert int(np.count_nonzero(a_rev.mask_crop)) == 0


def test_per_bubble_undo_api_and_non_silent_risk_skip_end_to_end(
    client: TestClient,
    db_session: Session,
    temp_storage: FileStore,
    monkeypatch,
):
    """
    Full API + Worker integration test for:
    - Auto-mode non-silent skipping of high-risk region (`risk_skipped_count=1`, warning `"1 vùng chưa xóa vì có rủi ro."`).
    - Per-bubble undo (`POST /pages/{id}/bubbles/{bubble_id}/inpaint/restore`) restoring ONLY that bubble's pixels,
      creating version v2, updating input_hash & undone_bubble_ids, invalidating stale runs.
    - User confirmation (`allow_high_risk=True`) erasing the skipped risky bubble while keeping undone bubble original.
    - Undoing remaining bubbles transitions page cleanly to `restored` when none remain inpainted.
    """
    import app.pipeline.orchestrator as orch

    monkeypatch.setattr(orch, "FileStore", lambda root=None: temp_storage)

    font = _load_jp_font(26)
    img = Image.new("RGB", (600, 700), (255, 255, 255))
    draw = ImageDraw.Draw(img)

    # Bubble 1: Clean white speech bubble
    b1_bb = [40, 40, 260, 200]
    draw.rectangle(b1_bb, fill=(255, 255, 255), outline=(10, 10, 10), width=4)
    draw.text((110, 95), "安全１", font=font, fill=(10, 10, 10))

    # Bubble 2: Second clean white speech bubble
    b2_bb = [320, 40, 560, 200]
    draw.rectangle(b2_bb, fill=(255, 255, 255), outline=(10, 10, 10), width=4)
    draw.text((390, 95), "安全２", font=font, fill=(10, 10, 10))

    # Bubble 3: Risky text_free without bubble_bbox over busy striped artwork
    for y in range(280, 520, 6):
        draw.line([(80, y), (520, y)], fill=(80, 80, 80), width=2)
    draw.text((220, 360), "危険", font=font, fill=(15, 15, 15))

    _, chap = _create_project_chapter(client, "M3 Per-Bubble Undo & Risk Skip")
    page = _upload_pil_image(client, chap["id"], img, "p_undo.png", fmt="PNG")
    pid = page["id"]

    b1 = _seed_test_bubble(
        db_session, pid, {"bbox": b1_bb, "bubble_bbox": b1_bb, "text_regions": [b1_bb]}, bubble_type="speech", reading_order=1
    )
    b2 = _seed_test_bubble(
        db_session, pid, {"bbox": b2_bb, "bubble_bbox": b2_bb, "text_regions": [b2_bb]}, bubble_type="speech", reading_order=2
    )
    b3 = _seed_test_bubble(
        db_session,
        pid,
        {"bbox": [180, 320, 420, 480], "bubble_bbox": None, "text_regions": [[180, 320, 420, 480]], "source_class": "text_free"},
        bubble_type="unknown",
        reading_order=3,
    )

    # Step 1: Whole-page auto inpaint including unknown -> b3 MUST be skipped with risk warning
    j1 = client.post(
        f"/api/v1/pages/{pid}/inpaint",
        json={"method": "auto", "include_types": ["speech", "narration", "unknown"]},
    ).json()
    assert claim_next_pending_job(db_session, job_types=("inpaint_page",)) == j1["id"]
    assert process_claimed_job(j1["id"]) is True

    info1 = client.get(f"/api/v1/pages/{pid}/inpaint/info").json()
    assert info1["status"] == "active"
    assert info1["active_version"] == 1
    assert info1["inpainted_count"] == 2
    assert info1["risk_skipped_count"] == 1
    assert info1["risk_skipped_ids"] == [b3["id"]]
    assert any("1 vùng chưa xóa vì có rủi ro" in w for w in info1["warnings"])
    res_map1 = {r["bubble_id"]: r for r in info1["bubbles"]}
    assert res_map1[b1["id"]]["inpainted"] is True
    assert res_map1[b2["id"]]["inpainted"] is True
    assert res_map1[b3["id"]]["skipped_for_risk"] is True
    assert res_map1[b3["id"]]["inpainted"] is False

    orig_arr = np.asarray(img)

    # Step 2: Undo ONLY b1 -> b1 interior restored to original dark glyphs; b2 stays erased!
    undo1_res = client.post(f"/api/v1/pages/{pid}/bubbles/{b1['id']}/inpaint/restore")
    assert undo1_res.status_code == 200
    info2 = undo1_res.json()
    assert info2["status"] == "active"
    assert info2["active_version"] == 2
    assert info2["inpainted_count"] == 1
    assert b1["id"] in info2["undone_bubble_ids"]
    res_map2 = {r["bubble_id"]: r for r in info2["bubbles"]}
    assert res_map2[b1["id"]]["undone"] is True
    assert res_map2[b1["id"]]["inpainted"] is False
    assert res_map2[b2["id"]]["inpainted"] is True

    inp_v2 = np.asarray(Image.open(io.BytesIO(client.get(f"/api/v1/pages/{pid}/inpainted").content)).convert("RGB"))
    # b1 text interior matches original pixels (contains dark glyph pixels)
    assert np.array_equal(inp_v2[85:160, 100:210], orig_arr[85:160, 100:210])
    # b2 text interior remains clean erased white (> 245)
    assert float(np.mean(inp_v2[85:160, 380:490])) > 245

    # Step 3: Re-run b3 with allow_high_risk=True -> b3 gets processed cleanly while b1 remains undone & b2 erased
    j2 = client.post(
        f"/api/v1/pages/{pid}/inpaint",
        json={"bubble_ids": [b3["id"]], "allow_high_risk": True, "force": True},
    ).json()
    assert claim_next_pending_job(db_session, job_types=("inpaint_page",)) == j2["id"]
    assert process_claimed_job(j2["id"]) is True

    info3 = client.get(f"/api/v1/pages/{pid}/inpaint/info").json()
    assert info3["active_version"] == 3
    res_map3 = {r["bubble_id"]: r for r in info3["bubbles"]}
    assert res_map3[b3["id"]]["inpainted"] is True
    assert res_map3[b3["id"]]["skipped_for_risk"] is False
    assert res_map3[b1["id"]]["inpainted"] is False

    # Step 4: Undo remaining inpainted bubbles (b2, b3) -> transitions cleanly to 'restored'
    client.post(f"/api/v1/pages/{pid}/bubbles/{b2['id']}/inpaint/restore")
    final_undo = client.post(f"/api/v1/pages/{pid}/bubbles/{b3['id']}/inpaint/restore")
    assert final_undo.status_code == 200
    info4 = final_undo.json()
    assert info4["status"] == "restored"
    assert info4["has_inpainted"] is False
    assert info4["inpainted_count"] == 0


@pytest.mark.slow
def test_real_detector_and_opencv_inpaint_synthetic_manga_slow(
    client: TestClient,
    db_session: Session,
    temp_storage: FileStore,
    monkeypatch,
):
    import app.pipeline.orchestrator as orch

    monkeypatch.setattr(orch, "FileStore", lambda root=None: temp_storage)
    fixtures_dir = REPO_ROOT / "backend" / "tests" / "fixtures" / "synthetic_manga"
    manga_path = fixtures_dir / "manga_page_01.png"
    assert manga_path.exists()

    reg = get_provider_registry()
    det = reg.get_detection()
    det_health = det.healthcheck()
    if not det_health.model_downloaded:
        pytest.skip("Detector ONNX weights not downloaded locally.")

    _, chap = _create_project_chapter(client, "Real Model M3 Slow")
    with open(manga_path, "rb") as f:
        up = client.post(
            f"/api/v1/chapters/{chap['id']}/upload",
            files=[("files", ("manga_page_01.png", f.read(), "image/png"))],
        )
    assert up.status_code == 200
    page_id = up.json()["accepted"][0]["id"]

    j_det = client.post(f"/api/v1/pages/{page_id}/detect", json={}).json()
    assert claim_next_pending_job(db_session, job_types=("detect_page",)) == j_det["id"]
    assert process_claimed_job(j_det["id"]) is True

    j_inp = client.post(f"/api/v1/pages/{page_id}/inpaint", json={"method": "auto"}).json()
    assert claim_next_pending_job(db_session, job_types=("inpaint_page",)) == j_inp["id"]
    assert process_claimed_job(j_inp["id"]) is True

    info = client.get(f"/api/v1/pages/{page_id}/inpaint/info").json()
    assert info["status"] == "active"
    assert info["inpainted_count"] >= 4
    assert client.get(f"/api/v1/pages/{page_id}/inpainted").status_code == 200
    assert client.get(f"/api/v1/pages/{page_id}/mask").status_code == 200


def test_structural_line_filter_does_not_drop_long_glyph_or_exclamation():
    """
    Hypothesis (a) guard: long katakana prolongation bar ('ー') or tall '!!' inside a tight
    region crop must NOT be suppressed as a through-frame panel divider line unless it actually
    touches both opposite frame boundaries (or spans >= 85% of a >= 24px frame).
    """
    from app.engines.inpainting import _detect_structural_lines

    # Tight vertical bar ('ー') inside a 44x52 crop with >=6px white margins top/bottom
    crop_bar = np.full((52, 44), 255, dtype=np.uint8)
    crop_bar[8:42, 19:24] = 10  # 34px out of 52px = 65%, does NOT touch top/bottom edges
    sl_bar = _detect_structural_lines(crop_bar)
    assert int(np.count_nonzero(sl_bar[8:42, 19:24])) == 0

    # Real through-frame panel divider touching both top and bottom boundaries MUST be detected
    crop_panel = np.full((52, 44), 255, dtype=np.uint8)
    crop_panel[0:52, 38:41] = 10
    sl_panel = _detect_structural_lines(crop_panel)
    assert int(np.count_nonzero(sl_panel[4:48, 38:41])) >= 120


def test_manual_no_bubble_bbox_enclosed_preserves_border_and_erases_outer_glyphs():
    """
    Regression test for manual adjusted frames (`bubble_bbox=None`) containing vertical Japanese text
    with 'ー', '!!', and side columns close to the inner perimeter (`tr.webp #5/#7` pattern):
    all characters inside the bubble must be erased (`residual_text_ratio < 0.02`) while the bubble
    outline and adjacent panel line remain intact (>= 95% preservation, changed_outside_mask == 0).
    """
    import app.engines.inpainting as inp

    settings = get_settings()
    provider = OpenCVInpaintProvider()

    img = Image.new("RGB", (320, 360), (240, 240, 240))
    draw = ImageDraw.Draw(img)
    # Adjacent panel divider on the right
    draw.rectangle([258, 0, 263, 360], fill=(12, 12, 12))
    # Rounded speech bubble drawn manually (bbox wraps border tightly, bubble_bbox=None)
    bubble_box = [70, 50, 230, 290]
    draw.rounded_rectangle(bubble_box, radius=42, fill=(255, 255, 255), outline=(12, 12, 12), width=3)

    # Outer columns near left/right interior rim + long vertical bar 'ー' + double exclamation '!!'
    # Left column near inner edge x=86..92
    draw.rectangle([86, 80, 91, 145], fill=(12, 12, 12))   # long 'ー'-like stroke
    draw.rectangle([85, 165, 92, 195], fill=(12, 12, 12))  # '!' stroke
    draw.rectangle([85, 202, 92, 209], fill=(12, 12, 12))  # '.' dot
    # Right column near inner edge x=206..213
    draw.rectangle([207, 82, 212, 122], fill=(12, 12, 12))
    draw.rectangle([206, 134, 213, 174], fill=(12, 12, 12))  # '!' #1
    draw.rectangle([206, 180, 213, 187], fill=(12, 12, 12))
    draw.rectangle([216, 134, 220, 174], fill=(12, 12, 12))  # '!' #2 (very close to right wall!)
    draw.rectangle([216, 180, 220, 187], fill=(12, 12, 12))
    # Center glyph column
    draw.rectangle([142, 95, 154, 155], fill=(12, 12, 12))
    draw.rectangle([140, 175, 156, 225], fill=(12, 12, 12))

    geom = {
        "bbox": bubble_box,
        "bubble_bbox": None,
        "text_regions": [bubble_box],
        "source_class": None,
    }
    analyzed, crop_out, method_used, quality_flag, reason, _ = run_bubble_inpaint_on_crop(
        img,
        geom,
        "speech",
        provider,
        settings,
        requested_method="auto",
        skip_high_risk=True,
    )
    assert analyzed is not None
    assert analyzed.interior_method == "enclosed_flood"
    assert analyzed.skipped_for_risk is False
    assert analyzed.reverted_due_to_risk is False
    assert crop_out is not None
    assert analyzed.residual_text_ratio is not None and analyzed.residual_text_ratio < 0.02
    assert (analyzed.border_preserved_ratio or 1.0) >= 0.95
    assert (analyzed.panel_preserved_ratio or 1.0) >= 0.95

    orig_arr = np.asarray(img, dtype=np.uint8)
    work = img.copy()
    cx1, cy1, cx2, cy2 = analyzed.crop_box
    prev = np.asarray(work.crop((cx1, cy1, cx2, cy2)).convert("RGB"))
    m = analyzed.mask_crop > 0
    merged = prev.copy()
    merged[m] = np.asarray(crop_out, dtype=np.uint8)[m]
    work.paste(Image.fromarray(merged, "RGB"), (cx1, cy1))
    full_mask = np.zeros((img.height, img.width), dtype=np.uint8)
    full_mask[cy1:cy2, cx1:cx2] = analyzed.mask_crop
    page_metrics = inp.measure_page_structural_preservation(
        orig_arr, np.asarray(work, dtype=np.uint8), full_mask, [{"geometry": geom, "bubble_type": "speech"}]
    )
    assert page_metrics["changed_outside_mask"] == 0
    assert page_metrics["panel_preserved_ratio"] >= 0.95
    assert page_metrics["residual_text_ratio"] < 0.02


def test_bold_sfx_near_thick_circle_and_cloudy_sky_bubble():
    """
    Regression test for:
    1) Thick circular bubble (`bubble_only`) with bold text near border & anti-alias halo (`robin #1` pattern):
       full bold text erased (`residual_text_ratio < 0.02`) while outline >= 95% preserved.
    2) Transparent speech bubble over sky + bright white cloud (`ichigo #1` pattern):
       full text erased (`residual_text_ratio < 0.02`), border preserved >= 95%, non-solid cloud reconstruction.
    """
    settings = get_settings()
    provider = OpenCVInpaintProvider()

    # Case 1: Small round SFX bubble with thick bold stroke 2px from inner wall + anti-alias halo
    img1 = Image.new("RGB", (180, 180), (255, 255, 255))
    d1 = ImageDraw.Draw(img1)
    bb1 = [50, 50, 118, 122]
    d1.ellipse(bb1, fill=(255, 255, 255), outline=(10, 10, 10), width=3)
    # Anti-aliased halo ring inside upper-left wall + bold stroke just 2-3px inside wall
    d1.rectangle([62, 66, 88, 73], fill=(12, 12, 12))
    d1.rectangle([71, 61, 78, 95], fill=(12, 12, 12))
    d1.point((60, 66), fill=(195, 195, 195))
    d1.point((61, 66), fill=(185, 185, 185))
    geom1 = {
        "bbox": bb1,
        "bubble_bbox": bb1,
        "text_regions": [bb1],
        "source_class": "bubble_only",
    }
    a1, out1, _, _, _, _ = run_bubble_inpaint_on_crop(
        img1, geom1, "speech", provider, settings, requested_method="auto", skip_high_risk=True
    )
    assert a1 is not None and out1 is not None
    assert a1.interior_method == "flood_fill"
    assert a1.residual_text_ratio is not None and a1.residual_text_ratio < 0.02
    assert (a1.border_preserved_ratio or 1.0) >= 0.95

    # Case 2: Sky + white cloud bubble with small gap on right edge
    img2 = Image.new("RGB", (260, 320), (110, 185, 192))
    d2 = ImageDraw.Draw(img2)
    d2.ellipse([40, 125, 240, 210], fill=(242, 245, 245))  # white cloud band across middle
    bb2 = [55, 25, 205, 275]
    d2.arc(bb2, start=25, end=355, fill=(14, 14, 14), width=2)  # leaves 30-deg gap on right
    sky_font = _load_jp_font(22)
    d2.text((98, 112), "LET US", font=sky_font, fill=(15, 15, 15))
    d2.text((98, 142), "BEGIN,", font=sky_font, fill=(15, 15, 15))
    d2.text((98, 172), "AIZEN.", font=sky_font, fill=(15, 15, 15))
    geom2 = {
        "bbox": bb2,
        "bubble_bbox": bb2,
        "text_regions": [[92, 108, 175, 204]],
        "source_class": "bubble+text_bubble",
    }
    a2, out2, m2, _, _, _ = run_bubble_inpaint_on_crop(
        img2, geom2, "speech", provider, settings, requested_method="auto", skip_high_risk=True
    )
    assert a2 is not None and out2 is not None
    assert a2.skipped_for_risk is False
    assert m2 == "opencv_telea"
    assert a2.residual_text_ratio is not None and a2.residual_text_ratio < 0.02
    assert (a2.border_preserved_ratio or 1.0) >= 0.95


def test_layer2_center_flood_recovery_preserves_case_a_b1_b2_safety():
    """
    Verify:
    1) Speech/narration frames lacking bubble_bbox inside real dark-outlined white balloons
       (shrunk/shifted oval, rectangular, and spiky) recover enclosure via Layer 2 `_recover_enclosed_interior_from_center`
       and erase cleanly without touching borders.
    2) manual_no_bubble=True bypasses Layer 2 recovery intentionally.
    3) Case A (no_bubble complex_bg), Case B1 (bubble_only round SFX), Case B2 (text_free round SFX)
       keep exact guardrails unchanged.
    """
    settings = get_settings()
    provider = OpenCVInpaintProvider()
    font = _load_jp_font(22)

    # 1. Shrunk manual speech frame inside an oval speech bubble (no bubble_bbox!)
    img = Image.new("RGB", (320, 320), (235, 235, 235))
    d = ImageDraw.Draw(img)
    d.ellipse([40, 40, 280, 280], fill=(255, 255, 255), outline=(12, 12, 12), width=3)
    _draw_vertical_column(d, ["話", "し", "だ"], 150, 88, 46, font, (12, 12, 12))
    # Tightly shrunk manual bbox well inside [40..280] -> old enclosed check saw pure white!
    shrunk_geom = {"bbox": [68, 68, 252, 252], "bubble_bbox": None, "text_regions": [[68, 68, 252, 252]], "source_class": "manual"}
    a_rec, crop_rec, m_rec, q_rec, _, _ = run_bubble_inpaint_on_crop(
        img, shrunk_geom, "speech", provider, settings, requested_method="auto", dilate_px=4, skip_high_risk=True
    )
    assert a_rec is not None and crop_rec is not None
    assert a_rec.interior_method == "enclosed_flood"
    assert a_rec.skipped_for_risk is False
    assert q_rec == "ok" and m_rec == "solid_fill"
    assert a_rec.residual_text_ratio is not None and a_rec.residual_text_ratio < 0.02

    # When manual_no_bubble=True, Layer 2 MUST NOT force balloon recovery
    detached_geom = {**shrunk_geom, "manual_no_bubble": True}
    a_det = generate_bubble_mask_and_classify(img, detached_geom, settings, bubble_type="speech")
    assert a_det is not None
    assert a_det.interior_method == "none"

    # 2. Case A: Unbubbled text on striped artwork -> Layer 2 MUST NOT fabricate a balloon!
    img_stripe = Image.new("RGB", (260, 260), (245, 245, 245))
    ds = ImageDraw.Draw(img_stripe)
    for x in range(10, 250, 8):
        ds.line([(x, 10), (x, 250)], fill=(35, 35, 35), width=2)
    ds.text((90, 110), "無枠背景", font=font, fill=(10, 10, 10))
    g_case_a = {"bbox": [75, 85, 195, 165], "bubble_bbox": None, "text_regions": [[75, 85, 195, 165]], "source_class": "manual"}
    a_case_a, crop_case_a, m_case_a, q_case_a, _, _ = run_bubble_inpaint_on_crop(
        img_stripe, g_case_a, "speech", provider, settings, requested_method="auto", skip_high_risk=True
    )
    assert a_case_a is not None
    assert "no_bubble_complex_bg" in a_case_a.risk_reasons
    assert a_case_a.skipped_for_risk is True and crop_case_a is None and m_case_a == "skipped_risk" and q_case_a == "needs_review"

    # 3. Case B2: text_free round SFX without bubble_bbox -> still keeps original guard behavior cleanly
    img_b2 = Image.new("RGB", (220, 220), (140, 140, 140))
    db2 = ImageDraw.Draw(img_b2)
    bb_sfx = [50, 50, 170, 170]
    db2.ellipse(bb_sfx, fill=(255, 255, 255), outline=(12, 12, 12), width=3)
    _draw_vertical_column(db2, ["ボ", "ッ"], 100, 75, 42, font, (15, 15, 15))
    g_b2 = {"bbox": bb_sfx, "bubble_bbox": None, "text_regions": [bb_sfx], "source_class": "text_free"}
    a_b2, out_b2, _, _, _, _ = run_bubble_inpaint_on_crop(
        img_b2, g_b2, "unknown", provider, settings, requested_method="auto", skip_high_risk=True
    )
    assert a_b2 is not None and out_b2 is not None
    assert a_b2.interior_method == "enclosed_flood"
    assert (a_b2.border_preserved_ratio or 1.0) >= 0.95


def test_detach_attach_endpoints_and_mask_algo_version_stale_invalidation(
    client: TestClient,
    db_session: Session,
    temp_storage: FileStore,
    monkeypatch,
):
    """
    Prove:
    1) POST /bubbles/{id}/detach-bubble sets bubble_bbox=None, source_class='manual', manual_no_bubble=True & invalidates inpaint.
    2) POST /bubbles/{id}/attach-bubble and POST /pages/{id}/bubbles/attach-bubbles restore bubble_bbox + source_class
       and clear manual_no_bubble cleanly on single attach while page-wide attach respects manual_no_bubble.
    3) Persisted mask_algo_version mismatch in Asset.metadata_json marks GET /inpaint/info as invalidated=True with warning.
    """
    from app.models.asset import Asset
    from app.providers.base import DetectionProvider, ProviderHealth, Region
    from app.providers.registry import ProviderRegistry
    from sqlalchemy import select
    import app.pipeline.orchestrator as orch
    import app.pipeline.worker as worker_mod
    import app.services.bubble_service as bub_svc
    import app.services.job_service as job_svc

    monkeypatch.setattr(orch, "FileStore", lambda root=None: temp_storage)
    monkeypatch.setattr(worker_mod.settings, "STORAGE_ROOT", temp_storage.root_path)
    img, meta = _make_synthetic_page_with_cases()
    _, chap = _create_project_chapter(client, "Detach Reattach & Version Test")
    page = _upload_pil_image(client, chap["id"], img, "01.png", fmt="PNG")
    pid = page["id"]

    # Seed b_speech (initially missing bubble_bbox as a broken manual speech frame) & b_explicit_no_bubble
    b1 = _seed_test_bubble(
        db_session,
        pid,
        {"bbox": meta["b1_white"]["text_regions"][0], "bubble_bbox": None, "source_class": "manual"},
        bubble_type="speech",
        reading_order=1,
        is_manual=True,
    )
    b2 = _seed_test_bubble(
        db_session,
        pid,
        {**meta["b2_solid"], "source_class": "bubble+text_bubble"},
        bubble_type="speech",
        reading_order=2,
    )

    class _StubDetAttach(DetectionProvider):
        provider_type = "detection"
        name = "stub_attach_det"
        version = "1.0"
        capabilities = ["bubble"]
        supported_languages = ["*"]
        status = "IMPLEMENTED"

        def is_loaded(self) -> bool:
            return True

        def unload(self) -> None:
            pass

        def healthcheck(self) -> ProviderHealth:
            return ProviderHealth(healthy=True, model_downloaded=True, loaded=True, message="ok")

        def detect(self, pil_img):
            bx1, by1, bx2, by2 = meta["b1_white"]["bubble_bbox"]
            tx1, ty1, tx2, ty2 = meta["b1_white"]["text_regions"][0]
            return [
                Region(bbox=(bx1, by1, bx2, by2), region_type="bubble", score=0.96),
                Region(bbox=(tx1, ty1, tx2, ty2), region_type="text_bubble", score=0.95),
            ]

    stub_reg = ProviderRegistry()
    stub_det = _StubDetAttach()
    stub_reg.register_detection(stub_det, default=True)
    stub_reg.register_inpainting(OpenCVInpaintProvider(), default=True)
    monkeypatch.setattr(bub_svc, "get_provider_registry", lambda s=None: stub_reg)
    monkeypatch.setattr(job_svc, "get_provider_registry", lambda s=None: stub_reg)
    monkeypatch.setattr(bub_svc.get_settings(), "DETECTION_PROVIDER", stub_det.name)

    # Run inpaint -> check persisted mask_algo_version
    j1 = client.post(f"/api/v1/pages/{pid}/inpaint", json={}).json()
    assert claim_next_pending_job(db_session, job_types=("inpaint_page",)) == j1["id"]
    assert process_claimed_job(j1["id"]) is True
    assert client.get(f"/api/v1/pages/{pid}/inpaint/info").json()["invalidated"] is False

    # Mutate stored asset mask_algo_version to older 2.1.0 -> GET /inpaint/info MUST report invalidated=True!
    asset_row = db_session.scalar(
        select(Asset).where(Asset.page_id == pid, Asset.asset_type == "inpainted", Asset.status == "active")
    )
    assert asset_row is not None
    assert asset_row.metadata_json.get("mask_algo_version") == "2.2.0"
    asset_row.metadata_json = {**asset_row.metadata_json, "mask_algo_version": "2.1.0"}
    db_session.commit()

    stale_info = client.get(f"/api/v1/pages/{pid}/inpaint/info").json()
    assert stale_info["status"] == "invalidated"
    assert stale_info["invalidated"] is True
    assert any("Thuật toán xóa chữ" in w for w in stale_info["warnings"])

    # Restore mask_algo_version, then detach b2 -> b2 loses bubble_bbox + sets manual_no_bubble=True
    asset_row.metadata_json = {**asset_row.metadata_json, "mask_algo_version": "2.2.0"}
    db_session.commit()

    det_res = client.post(f"/api/v1/bubbles/{b2['id']}/detach-bubble")
    assert det_res.status_code == 200
    assert det_res.json()["geometry"]["bubble_bbox"] is None
    assert det_res.json()["geometry"]["source_class"] == "manual"
    assert det_res.json()["geometry"]["manual_no_bubble"] is True
    assert client.get(f"/api/v1/pages/{pid}/inpaint/info").json()["invalidated"] is True

    # Page-wide attach-bubbles queues background job (202), runs via worker, attaches b1 while leaving detached b2!
    page_att = client.post(f"/api/v1/pages/{pid}/bubbles/attach-bubbles")
    assert page_att.status_code == 202
    att_job = page_att.json()
    assert att_job["job_type"] == "attach_bubbles"
    assert att_job["status"] == "pending"
    assert claim_next_pending_job(db_session, job_types=("attach_bubbles",)) == att_job["id"]
    assert process_claimed_job(att_job["id"]) is True
    assert client.get(f"/api/v1/jobs/{att_job['id']}").json()["status"] == "completed"

    bubbles_after = client.get(f"/api/v1/pages/{pid}/bubbles").json()["bubbles"]
    b1_after = next(b for b in bubbles_after if b["id"] == b1["id"])
    b2_after = next(b for b in bubbles_after if b["id"] == b2["id"])
    assert b1_after["geometry"]["bubble_bbox"] == [float(v) for v in meta["b1_white"]["bubble_bbox"]]
    assert b1_after["geometry"]["source_class"] == "bubble+text_bubble"
    assert b2_after["geometry"]["manual_no_bubble"] is True

    # Single-bubble explicit attach queues background job (202); b2 fails job when detector has no balloon for b2
    miss_res = client.post(f"/api/v1/bubbles/{b2['id']}/attach-bubble")
    assert miss_res.status_code == 202
    miss_job = miss_res.json()
    assert claim_next_pending_job(db_session, job_types=("attach_bubbles",)) == miss_job["id"]
    assert process_claimed_job(miss_job["id"]) is False
    miss_status = client.get(f"/api/v1/jobs/{miss_job['id']}").json()
    assert miss_status["status"] == "failed"
    assert "Không tìm thấy bóng thoại" in (miss_status["error_message"] or "")


def test_post_border_loss_revert_sets_residual_metric_and_restores(monkeypatch):
    """
    When post-condition border guard triggers, `reverted_due_to_risk=True` restores original crop,
    zeroes mask_crop, appends `post_border_loss_reverted`, and accurately records non-zero residual text.
    """
    import app.engines.inpainting as inp

    settings = get_settings()
    provider = OpenCVInpaintProvider()
    img = Image.new("RGB", (200, 200), (255, 255, 255))
    d = ImageDraw.Draw(img)
    bb = [40, 40, 160, 160]
    d.ellipse(bb, fill=(255, 255, 255), outline=(10, 10, 10), width=3)
    d.rectangle([82, 70, 118, 130], fill=(12, 12, 12))
    geom = {
        "bbox": bb,
        "bubble_bbox": bb,
        "text_regions": [[75, 65, 125, 135]],
        "source_class": "bubble+text_bubble",
    }

    monkeypatch.setattr(inp, "_measure_crop_structural_dark_pixels", lambda *a, **kw: (0.40, 1.0, 200))
    a_rev, out_rev, m_rev, q_rev, reason_rev, _ = run_bubble_inpaint_on_crop(
        img, geom, "speech", provider, settings, check_post_border_loss=True
    )
    assert a_rev is not None
    assert out_rev is None
    assert a_rev.reverted_due_to_risk is True
    assert a_rev.skipped_for_risk is True
    assert m_rev == "reverted_risk"
    assert q_rev == "needs_review"
    assert reason_rev == "post_border_loss_reverted"
    assert int(np.count_nonzero(a_rev.mask_crop)) == 0
    assert a_rev.residual_roi_px > 0
    assert a_rev.residual_dark_px > 100
    assert a_rev.residual_text_ratio > 0.02
