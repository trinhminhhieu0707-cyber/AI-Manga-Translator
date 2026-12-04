r"""
Slow integration tests using REAL downloaded ONNX models
(ogkalu/comic-text-and-bubble-detector + mayocream/manga-ocr-onnx).

Automatically skipped if local weights have not been downloaded yet.
Run explicitly via:
    backend\.venv\Scripts\python.exe -m pytest -m slow -v
"""

from __future__ import annotations

import json
from pathlib import Path
import pytest
from PIL import Image

from app.config import get_settings
from app.engines.bubble_grouping import group_detector_regions
from app.engines.reading_order import ReadingOrderNode, compute_reading_order
from app.engines.tiling import (
    TileDetectionItem,
    compute_iou,
    compute_tile_windows,
    crop_tile_image,
    is_box_clipped_at_internal_boundary,
    map_tile_bbox_to_original,
    merge_tile_detections,
)
from app.providers.detection.rtdetr_onnx import OgkaluRTDetrOnnxProvider
from app.providers.ocr.manga_ocr_onnx import MangaOcrOnnxProvider


REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURES_DIR = REPO_ROOT / "backend" / "tests" / "fixtures" / "synthetic_manga"


def _get_real_providers():
    settings = get_settings()
    det = OgkaluRTDetrOnnxProvider(
        model_dir=settings.MODELS_ROOT / "detection" / "ogkalu-comic-text-and-bubble-detector",
        model_filename=settings.DETECTION_MODEL_FILENAME,
        conf_threshold=settings.DETECTION_CONFIDENCE_THRESHOLD,
        input_size=settings.DETECTION_INPUT_SIZE,
    )
    ocr = MangaOcrOnnxProvider(
        model_dir=settings.MODELS_ROOT / "ocr" / "mayocream-manga-ocr-onnx",
    )
    return det, ocr


@pytest.mark.slow
def test_real_manga_page_detect_ocr_reading_order():
    det, ocr = _get_real_providers()
    if not det.healthcheck().model_downloaded or not ocr.healthcheck().model_downloaded:
        pytest.skip("Real ONNX models not downloaded; run scripts/download_models.py")

    manifest = json.loads((FIXTURES_DIR / "manifest.json").read_text(encoding="utf-8"))
    manga_meta = manifest["pages"][0]
    img_path = FIXTURES_DIR / manga_meta["image_path"]

    with Image.open(img_path) as im:
        rgb = im.convert("RGB")
        regions = det.detect(rgb)
        grouped = group_detector_regions(
            [{"bbox": list(r.bbox), "region_type": r.region_type, "score": r.score} for r in regions],
            reading_direction="rtl",
            default_lang="ja",
        )
        assert len(grouped) >= 5

        nodes = [
            ReadingOrderNode(
                item_id=str(i),
                bbox=g.bubble_bbox or g.bbox,
                bubble_type=g.bubble_type,
            )
            for i, g in enumerate(grouped)
        ]
        order = compute_reading_order(nodes, reading_direction="rtl", page_width=rgb.width, page_height=rgb.height)
        assert len(order) == len(grouped)

        # Verify OCR reads non-empty Japanese text on detected regions
        matched_texts = 0
        for g in grouped:
            parts = []
            for rb in g.text_regions:
                crop = rgb.crop((int(rb[0]), int(rb[1]), int(rb[2]), int(rb[3])))
                res = ocr.recognize(crop, lang_hint="ja")
                if res.text:
                    parts.append(res.text)
            if "".join(parts):
                matched_texts += 1
        assert matched_texts >= 5


@pytest.mark.slow
def test_real_webtoon_10500px_tiling_no_boundary_duplicates():
    det, ocr = _get_real_providers()
    if not det.healthcheck().model_downloaded or not ocr.healthcheck().model_downloaded:
        pytest.skip("Real ONNX models not downloaded; run scripts/download_models.py")

    manifest = json.loads((FIXTURES_DIR / "manifest.json").read_text(encoding="utf-8"))
    wt_meta = manifest["pages"][1]
    wt_path = FIXTURES_DIR / wt_meta["image_path"]
    gt_boxes = [tuple(float(v) for v in b["bubble_bbox"]) for b in wt_meta["bubbles"]]

    with Image.open(wt_path) as im:
        rgb = im.convert("RGB")
        assert rgb.height >= 10000
        tiles = compute_tile_windows(rgb.width, rgb.height, trigger_height=2048, tile_height=1280, overlap=320)
        assert len(tiles) >= 10

        raw_items = []
        for tile in tiles:
            t_img = crop_tile_image(rgb, tile)
            for reg in det.detect(t_img):
                raw_items.append(
                    TileDetectionItem(
                        bbox=map_tile_bbox_to_original(reg.bbox, tile),
                        region_type=reg.region_type,
                        score=reg.score,
                        tile_index=tile.index,
                        clipped=is_box_clipped_at_internal_boundary(reg.bbox, tile, rgb.height),
                    )
                )
            t_img.close()

        merged = merge_tile_detections(raw_items)
        grouped = group_detector_regions(
            [{"bbox": list(m.bbox), "region_type": m.region_type, "score": m.score} for m in merged],
            reading_direction="rtl",
            default_lang="ja",
        )
        # Bubble #2 (y=1090..1470) sits across tile seam y=1280: verify exactly 1 detection matches it!
        boundary_gt = gt_boxes[1]
        matches_for_boundary = [
            g for g in grouped if compute_iou(g.bubble_bbox or g.bbox, boundary_gt) >= 0.50
        ]
        assert len(matches_for_boundary) == 1
        assert len(grouped) == len(gt_boxes)
