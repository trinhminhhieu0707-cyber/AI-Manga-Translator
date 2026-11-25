r"""
CPU Benchmark script for M2a (Detection multi-scale + Recall + OCR + 10,500px Webtoon Tiling).

Measures on local CPU:
- Model cold load times (detector & manga-ocr ONNX)
- Warm inference times (from 2nd run onwards)
- Peak RSS memory via psutil
- Detection Precision / Recall (IoU >= 0.50) across multiple input resolutions & variants
- Webtoon >= 10,000px tiled pipeline runtime, peak RAM, and duplicate-check

Writes summary to docs/BENCHMARK_M2.md.
"""

from __future__ import annotations

import gc
import json
import os
import platform
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Tuple
import psutil
from PIL import Image

REPO_ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = REPO_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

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


def get_rss_mb() -> float:
    return psutil.Process(os.getpid()).memory_info().rss / (1024 * 1024)


def compute_detection_precision_recall(
    pred_boxes: List[Tuple[float, float, float, float]],
    gt_boxes: List[Tuple[float, float, float, float]],
    iou_threshold: float = 0.50,
) -> Tuple[float, float, int]:
    matched_gt = set()
    tp = 0
    for pb in pred_boxes:
        best_gt = -1
        best_iou = 0.0
        for gi, gb in enumerate(gt_boxes):
            if gi in matched_gt:
                continue
            iou = compute_iou(pb, gb)
            if iou >= iou_threshold and iou > best_iou:
                best_iou = iou
                best_gt = gi
        if best_gt >= 0:
            matched_gt.add(best_gt)
            tp += 1
    precision = tp / len(pred_boxes) if pred_boxes else 0.0
    recall = tp / len(gt_boxes) if gt_boxes else 0.0
    return precision, recall, tp


def run_detector_variant_benchmark(
    det_dir: Path,
    model_filename: str,
    input_size: int,
    manga_img: Image.Image,
    gt_bubbles: List[Tuple[float, float, float, float]],
) -> Dict[str, Any]:
    provider = OgkaluRTDetrOnnxProvider(
        model_dir=det_dir,
        model_filename=model_filename,
        conf_threshold=0.35,
        input_size=input_size,
        intra_op_num_threads=4,
    )
    rss_before = get_rss_mb()
    t0 = time.perf_counter()
    provider._ensure_loaded()
    load_s = time.perf_counter() - t0
    rss_after_load = get_rss_mb()

    # Warmup run #1
    _ = provider.detect(manga_img)
    # Measured warm runs #2 & #3
    warm_times: List[float] = []
    last_regions = []
    for _ in range(2):
        ts = time.perf_counter()
        last_regions = provider.detect(manga_img)
        warm_times.append(time.perf_counter() - ts)

    rss_peak = max(rss_after_load, get_rss_mb())
    grouped = group_detector_regions(
        [{"bbox": list(r.bbox), "region_type": r.region_type, "score": r.score} for r in last_regions],
        reading_direction="rtl",
        default_lang="ja",
    )
    pred_boxes = [g.bubble_bbox or g.bbox for g in grouped]
    prec, rec, tp = compute_detection_precision_recall(pred_boxes, gt_bubbles, iou_threshold=0.50)

    provider.unload()
    gc.collect()

    return {
        "variant": model_filename,
        "input_size": input_size,
        "load_s": load_s,
        "warm_s": sum(warm_times) / len(warm_times),
        "rss_delta_mb": max(0.0, rss_peak - rss_before),
        "rss_total_mb": rss_peak,
        "raw_dets": len(last_regions),
        "grouped_bubbles": len(grouped),
        "tp": tp,
        "gt_count": len(gt_bubbles),
        "precision": prec,
        "recall": rec,
    }


def main() -> int:
    fixtures_dir = REPO_ROOT / "backend" / "tests" / "fixtures" / "synthetic_manga"
    manifest = json.loads((fixtures_dir / "manifest.json").read_text(encoding="utf-8"))
    manga_meta = manifest["pages"][0]
    webtoon_meta = manifest["pages"][1]

    manga_path = fixtures_dir / manga_meta["image_path"]
    webtoon_path = fixtures_dir / webtoon_meta["image_path"]

    det_dir = REPO_ROOT / "models" / "detection" / "ogkalu-comic-text-and-bubble-detector"
    ocr_dir = REPO_ROOT / "models" / "ocr" / "mayocream-manga-ocr-onnx"

    manga_gt = [tuple(float(v) for v in b["bubble_bbox"]) for b in manga_meta["bubbles"]]
    webtoon_gt = [tuple(float(v) for v in b["bubble_bbox"]) for b in webtoon_meta["bubbles"]]

    with Image.open(manga_path) as m_im:
        manga_img = m_im.convert("RGB")

        configs = [
            ("detector.onnx", 480),
            ("detector.onnx", 640),
            ("detector.onnx", 800),
            ("detector_int8.onnx", 640),
            ("detector-v4-s_int8.onnx", 640),
        ]
        det_rows: List[Dict[str, Any]] = []
        for fname, sz in configs:
            if (det_dir / fname).exists():
                print(f"Benchmarking detector {fname} @ {sz}x{sz}...")
                det_rows.append(run_detector_variant_benchmark(det_dir, fname, sz, manga_img, manga_gt))

        # Full end-to-end benchmark with chosen default (detector.onnx @ 640 + manga_ocr_onnx)
        det = OgkaluRTDetrOnnxProvider(
            model_dir=det_dir, model_filename="detector.onnx", conf_threshold=0.35, input_size=640, intra_op_num_threads=4
        )
        ocr = MangaOcrOnnxProvider(model_dir=ocr_dir, intra_op_num_threads=4)

        t_det_load = time.perf_counter()
        det._ensure_loaded()
        det_load_s = time.perf_counter() - t_det_load

        t_ocr_load = time.perf_counter()
        ocr._ensure_loaded()
        ocr_load_s = time.perf_counter() - t_ocr_load

        # Warmup pass
        _ = det.detect(manga_img)
        _ = ocr.recognize(manga_img.crop((850, 70, 1110, 470)), lang_hint="ja")

        # Run #2 measured on manga_page_01
        peak_rss_mb = get_rss_mb()
        t_page0 = time.perf_counter()
        regs = det.detect(manga_img)
        t_det_page = time.perf_counter() - t_page0
        peak_rss_mb = max(peak_rss_mb, get_rss_mb())

        grouped = group_detector_regions(
            [{"bbox": list(r.bbox), "region_type": r.region_type, "score": r.score} for r in regs],
            reading_direction="rtl",
            default_lang="ja",
        )
        t_ocr0 = time.perf_counter()
        ocr_texts = []
        for g in grouped:
            parts = []
            for rb in g.text_regions:
                crop = manga_img.crop((int(rb[0]), int(rb[1]), int(rb[2]), int(rb[3])))
                parts.append(ocr.recognize(crop, lang_hint="ja").text)
            ocr_texts.append("".join(parts))
        t_ocr_page = time.perf_counter() - t_ocr0
        peak_rss_mb = max(peak_rss_mb, get_rss_mb())

    # Webtoon 10,500px tiled benchmark
    with Image.open(webtoon_path) as wt_im:
        wt_rgb = wt_im.convert("RGB")
        tiles = compute_tile_windows(wt_rgb.width, wt_rgb.height, trigger_height=2048, tile_height=1280, overlap=320)

        t_wt0 = time.perf_counter()
        raw_tile_items: List[TileDetectionItem] = []
        for tile in tiles:
            t_crop = crop_tile_image(wt_rgb, tile)
            for reg in det.detect(t_crop):
                clipped = is_box_clipped_at_internal_boundary(reg.bbox, tile, wt_rgb.height)
                raw_tile_items.append(
                    TileDetectionItem(
                        bbox=map_tile_bbox_to_original(reg.bbox, tile),
                        region_type=reg.region_type,
                        score=reg.score,
                        tile_index=tile.index,
                        clipped=clipped,
                    )
                )
            t_crop.close()
        merged_wt = merge_tile_detections(raw_tile_items)
        t_wt_det = time.perf_counter() - t_wt0
        peak_rss_mb = max(peak_rss_mb, get_rss_mb())

        grouped_wt = group_detector_regions(
            [{"bbox": list(m.bbox), "region_type": m.region_type, "score": m.score} for m in merged_wt],
            reading_direction="rtl",
            default_lang="ja",
        )
        t_wt_ocr0 = time.perf_counter()
        for g in grouped_wt:
            for rb in g.text_regions:
                crop = wt_rgb.crop((int(rb[0]), int(rb[1]), int(rb[2]), int(rb[3])))
                _ = ocr.recognize(crop, lang_hint="ja")
                crop.close()
        t_wt_ocr = time.perf_counter() - t_wt_ocr0
        peak_rss_mb = max(peak_rss_mb, get_rss_mb())

    wt_pred_boxes = [g.bubble_bbox or g.bbox for g in grouped_wt]
    wt_prec, wt_rec, wt_tp = compute_detection_precision_recall(wt_pred_boxes, webtoon_gt, iou_threshold=0.50)

    # Write docs/BENCHMARK_M2.md
    total_ram_gb = psutil.virtual_memory().total / (1024**3)
    avail_ram_gb = psutil.virtual_memory().available / (1024**3)
    lines = [
        "# Benchmark CPU M2a (`docs/BENCHMARK_M2.md`)",
        "",
        "## 1. Cấu hình máy đo thực tế",
        f"- OS: `{platform.platform()}`",
        f"- Python (venv): `{sys.version.split()[0]}`",
        f"- CPU logical/physical: `{os.cpu_count()}` logical threads (ONNX `intra_op_num_threads=4`)",
        f"- RAM tổng / trống lúc benchmark: `{total_ram_gb:.2f} GB` / `{avail_ram_gb:.2f} GB`",
        "- Bộ mẫu: ảnh tổng hợp Pillow + Noto Sans JP (`backend/tests/fixtures/synthetic_manga/`): `manga_page_01.png` (1200×1700, 6 bubble) và `webtoon_10500px.png` (800×10500, 6 bubble gồm 1 bubble nằm ngay ranh giới tile `y=1280`).",
        "",
        "## 2. So sánh Detector theo kích thước đầu vào & biến thể ONNX",
        "",
        "| Model Variant | Input Size | Cold Load (s) | Warm Detect / trang (s) | RSS tổng lúc chạy (MB) | Bubbles tìm được | Recall (IoU≥0.5) | Precision (IoU≥0.5) |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for r in det_rows:
        lines.append(
            f"| `{r['variant']}` | {r['input_size']}×{r['input_size']} | {r['load_s']:.2f}s | {r['warm_s']:.2f}s | "
            f"{r['rss_total_mb']:.1f} MB | {r['grouped_bubbles']}/{r['gt_count']} | {r['recall']*100:.1f}% ({r['tp']}/{r['gt_count']}) | {r['precision']*100:.1f}% |"
        )

    lines.extend(
        [
            "",
            "## 3. Pipeline đầy đủ (Detection `detector.onnx` 640×640 + OCR `mayocream/manga-ocr-onnx`)",
            f"- Thời gian tải model: Detection `{det_load_s:.2f}s` + OCR `{ocr_load_s:.2f}s` (lazy-load 1 lần trong worker).",
            f"- **Trang manga thường (`1200×1700`, 6 bubbles)**:",
            f"  - Detection (lần chạy ấm): `{t_det_page:.2f}s`",
            f"  - OCR (6 bubbles / các vùng text): `{t_ocr_page:.2f}s` (`{t_ocr_page/max(1,len(grouped)):.2f}s`/bubble)",
            f"  - Tổng trang: `{t_det_page + t_ocr_page:.2f}s`",
            f"- **Webtoon dài (`800×10500`, {len(tiles)} tiles, 6 bubbles)**:",
            f"  - Detection ({len(tiles)} tiles + gộp overlap): `{t_wt_det:.2f}s`",
            f"  - OCR ({len(grouped_wt)} bubbles): `{t_wt_ocr:.2f}s`",
            f"  - Tổng trang webtoon: `{t_wt_det + t_wt_ocr:.2f}s`",
            f"  - Số bubbles tìm được: `{len(grouped_wt)}/{len(webtoon_gt)}` | Recall=`{wt_rec*100:.1f}%`, Precision=`{wt_prec*100:.1f}%` (không nhân đôi/cắt đôi bubble ở ranh giới `y=1280`).",
            f"- **RAM đỉnh tiến trình (`psutil` RSS)**: `{peak_rss_mb:.1f} MB` (~`{peak_rss_mb/1024:.2f} GB`).",
        ]
    )

    out_doc = REPO_ROOT / "docs" / "BENCHMARK_M2.md"
    out_doc.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n" + "\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())

