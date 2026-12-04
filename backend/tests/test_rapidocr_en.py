"""
Unit and real-model tests for English OCR (`rapidocr_en`), per-provider
confidence thresholds, and English `ocr_suspect` heuristics.
"""

from __future__ import annotations

from pathlib import Path
from typing import List, Tuple

import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFont

from app.config import Settings
from app.engines.review_flags import is_ocr_text_suspect, resolve_bubble_review_state
from app.providers.ocr.rapidocr_provider import (
    RapidOcrEnProvider,
    _segment_long_spaceless_tokens,
    _sort_ocr_line_items,
    join_english_lines,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
FONT_PATH = REPO_ROOT / "assets" / "fonts" / "NotoSansJP.ttf"


def _render_text_card(
    lines: List[str],
    *,
    bg: Tuple[int, int, int] = (255, 255, 255),
    fg: Tuple[int, int, int] = (10, 10, 10),
    font_size: int = 24,
    width: int = 360,
    pad: int = 18,
    line_gap: int = 8,
) -> Image.Image:
    font = ImageFont.truetype(str(FONT_PATH), font_size)
    bbox = font.getbbox("Ag")
    line_h = bbox[3] - bbox[1]
    height = pad * 2 + len(lines) * line_h + max(0, len(lines) - 1) * line_gap + 8
    im = Image.new("RGB", (width, height), bg)
    draw = ImageDraw.Draw(im)
    y = pad
    for ln in lines:
        draw.text((pad, y), ln, fill=fg, font=font)
        y += line_h + line_gap
    return im


def test_sort_boxes_reading_order_top_to_bottom_left_to_right():
    # Two rows: row 1 (y ~ 10), row 2 (y ~ 50); RapidOCR items use 4-point quad boxes
    boxes = [
        ([[100, 50], [180, 50], [180, 70], [100, 70]], "WORLD", 0.95),
        ([[10, 52], [80, 52], [80, 72], [10, 72]], "HELLO", 0.94),
        ([[10, 10], [150, 10], [150, 30], [10, 30]], "FIRST LINE", 0.96),
    ]
    ordered = _sort_ocr_line_items(boxes)
    assert [t for _, t, _ in ordered] == ["FIRST LINE", "HELLO", "WORLD"]


def test_join_english_lines_hyphenation_toggle():
    lines = ["IT WAS AN IM-", "POSSIBLE MISSION!"]
    assert join_english_lines(lines, join_hyphenated_words=False) == "IT WAS AN IM- POSSIBLE MISSION!"
    assert join_english_lines(lines, join_hyphenated_words=True) == "IT WAS AN IMPOSSIBLE MISSION!"


def test_split_long_spaceless_ascii_respects_threshold():
    short = "HELLOWORLD"
    assert _segment_long_spaceless_tokens(short, min_len=16) == short

    long_run = "WHATAREYOUDOINGHERE"
    split_out = _segment_long_spaceless_tokens(long_run, min_len=16)
    assert " " in split_out
    assert split_out.replace(" ", "") == long_run


def test_preprocess_inverts_dark_bg_and_upscales_small_crop(tmp_path: Path):
    provider = RapidOcrEnProvider(
        model_dir=tmp_path,
        invert_dark_bg_threshold=115.0,
        upscale_min_height_px=48,
        upscale_target_height_px=80,
        crop_pad_px=10,
    )
    dark_small = _render_text_card(
        ["HELLO"],
        bg=(15, 15, 15),
        fg=(245, 245, 245),
        font_size=20,
        width=90,
        pad=4,
    )
    arr = provider._preprocess_crop(dark_small)
    # After upscaling (min_side < 48 -> >= 80) + 10px padding each side => height >= 100
    assert arr.shape[0] >= 100
    # Dark background (15) with bright text (245) inverted to bright background (> 200)
    assert float(np.mean(arr)) > 200.0


def test_per_provider_threshold_and_suspect_heuristics():
    settings = Settings(
        LOW_OCR_CONFIDENCE_THRESHOLD_JA=0.88,
        LOW_OCR_CONFIDENCE_THRESHOLD_EN=0.78,
    )
    assert settings.resolve_low_ocr_threshold("rapidocr_en") == pytest.approx(0.78)
    assert settings.resolve_low_ocr_threshold("manga_ocr_onnx") == pytest.approx(0.88)

    # Confidence 0.82 is OK for rapidocr_en (>= 0.78) but low for manga_ocr_onnx (< 0.88)
    nr_en, reasons_en, _ = resolve_bubble_review_state(
        bubble_type="speech",
        bubble_status="detected",
        source_class="bubble+text_bubble",
        det_confidence=0.95,
        is_manual_bubble=False,
        ocr_text="HELLO THERE!",
        ocr_confidence=0.82,
        ocr_is_manual_edit=False,
        ocr_status="valid",
        low_det_threshold=0.50,
        low_ocr_threshold=settings.resolve_low_ocr_threshold("rapidocr_en"),
        crop_boxes=[[0, 0, 120, 40]],
        ocr_provider="rapidocr_en",
    )
    assert nr_en is False
    assert "ocr_low" not in reasons_en

    nr_ja, reasons_ja, _ = resolve_bubble_review_state(
        bubble_type="speech",
        bubble_status="detected",
        source_class="bubble+text_bubble",
        det_confidence=0.95,
        is_manual_bubble=False,
        ocr_text="こんにちは",
        ocr_confidence=0.82,
        ocr_is_manual_edit=False,
        ocr_status="valid",
        low_det_threshold=0.50,
        low_ocr_threshold=settings.resolve_low_ocr_threshold("manga_ocr_onnx"),
        crop_boxes=[[0, 0, 120, 40]],
        ocr_provider="manga_ocr_onnx",
    )
    assert nr_ja is True
    assert "ocr_low" in reasons_ja

    # English density: 20 chars in 1500 px^2 (75 px^2/char >= 55) is NOT suspect for rapidocr_en,
    # whereas it IS suspect for manga_ocr_onnx (< 145 px^2/char)
    assert is_ocr_text_suspect("HELLO MY FRIEND!", crop_boxes=[[0, 0, 50, 30]], ocr_provider="rapidocr_en") is False
    assert is_ocr_text_suspect("HELLO MY FRIEND!", crop_boxes=[[0, 0, 50, 30]], ocr_provider="manga_ocr_onnx") is True

    # Long spaceless ASCII run (>= 22 letters) triggers ocr_suspect for rapidocr_en
    assert is_ocr_text_suspect("WHATAREYOUDOINGRIGHTNOW", ocr_provider="rapidocr_en") is True


@pytest.mark.slow
def test_rapidocr_en_real_models_synthetic_cases():
    settings = Settings()
    model_dir = settings.MODELS_ROOT / "ocr" / "rapidocr-en"
    if not (model_dir / "PP-OCRv4" / "ch_PP-OCRv4_det_infer.onnx").exists():
        pytest.skip("rapidocr-en weights not downloaded")

    provider = RapidOcrEnProvider(
        model_dir=model_dir,
        mode="det_rec",
        invert_dark_bg_threshold=settings.OCR_EN_INVERT_DARK_BG_THRESHOLD,
        upscale_min_height_px=settings.OCR_EN_UPSCALE_MIN_HEIGHT_PX,
        upscale_target_height_px=settings.OCR_EN_UPSCALE_TARGET_HEIGHT_PX,
        crop_pad_px=settings.OCR_EN_CROP_PAD_PX,
        intra_op_num_threads=settings.ORT_INTRA_OP_THREADS,
        inter_op_num_threads=settings.ORT_INTER_OP_THREADS,
    )

    # 1. Multi-line ALL CAPS
    caps_img = _render_text_card(["WAIT A SECOND!", "WHAT ARE YOU", "DOING HERE?!"])
    res_caps = provider.recognize(caps_img)
    assert "WAIT" in res_caps.text.upper()
    assert "SECOND" in res_caps.text.upper()
    assert "DOING" in res_caps.text.upper()
    assert res_caps.confidence >= 0.78

    # 2. Dark background / light text (inversion)
    dark_img = _render_text_card(["I WILL NEVER", "FORGIVE YOU!"], bg=(18, 18, 18), fg=(245, 245, 245))
    res_dark = provider.recognize(dark_img)
    assert "NEVER" in res_dark.text.upper()
    assert "FORGIVE" in res_dark.text.upper()

    # 3. Small crop (upscaling)
    small_img = _render_text_card(["THIS IS FINE."], font_size=11, width=160, pad=6, line_gap=4)
    res_small = provider.recognize(small_img)
    assert "FINE" in res_small.text.upper()

    # 4. End-of-line hyphenation (OFF vs ON)
    hyph_img = _render_text_card(["IT WAS AN IM-", "POSSIBLE MISSION!"])
    res_off = provider.recognize(hyph_img, join_hyphenated_override=False)
    res_on = provider.recognize(hyph_img, join_hyphenated_override=True)
    assert "IM-" in res_off.text.upper() or "IM -" in res_off.text.upper()
    assert "IMPOSSIBLE" in res_on.text.upper()
