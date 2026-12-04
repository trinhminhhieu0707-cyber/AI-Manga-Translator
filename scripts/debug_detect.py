r"""
Manual local debug script for running the real M2a pipeline
(Detection + Tiling + XY-cut Panel Split + OCR + Reading Order)
on one comic image or a directory of images, writing annotated images,
JSON reports, and pure-coordinate test fixtures to a gitignored directory (debug_output/).

Usage:
    backend\.venv\Scripts\python.exe scripts\debug_detect.py <image_or_dir>
    backend\.venv\Scripts\python.exe scripts\debug_detect.py test_samples --variant v4-s_int8 --input-size 640
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Tuple
import psutil
from PIL import Image, ImageDraw, ImageFont, ImageOps

REPO_ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = REPO_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.config import get_settings
from app.engines.bubble_grouping import group_detector_regions
from app.engines.language_detect import infer_page_language_from_ocr
from app.engines.panel_split import PanelRegion, assign_bubbles_to_panels, split_panels_xy_cut
from app.engines.reading_order import ReadingOrderNode, compute_reading_order
from app.engines.review_flags import check_low_resolution_warning, compute_review_reasons, is_ocr_text_suspect
from app.engines.tiling import (
    TileDetectionItem,
    compute_tile_windows,
    crop_tile_image,
    is_box_clipped_at_internal_boundary,
    map_tile_bbox_to_original,
    merge_tile_detections,
)
from app.providers.detection.rtdetr_onnx import OgkaluRTDetrOnnxProvider
from app.providers.ocr.manga_ocr_onnx import MangaOcrOnnxProvider


SUPPORTED_EXTS = {".png", ".jpg", ".jpeg", ".webp"}
VARIANT_MAP = {
    "fp32": "detector.onnx",
    "int8": "detector_int8.onnx",
    "v4-s_int8": "detector-v4-s_int8.onnx",
}


def _get_rss_mb() -> float:
    return psutil.Process(os.getpid()).memory_info().rss / (1024 * 1024)


def _load_badge_font(size: int = 20) -> ImageFont.ImageFont:
    font_path = REPO_ROOT / "assets" / "fonts" / "NotoSansJP.ttf"
    if font_path.exists():
        try:
            return ImageFont.truetype(str(font_path), size=size)
        except Exception:
            pass
    return ImageFont.load_default()


def _collect_images(target: Path) -> List[Path]:
    if target.is_file():
        return [target]
    if target.is_dir():
        return sorted(
            p for p in target.iterdir()
            if p.is_file() and p.suffix.lower() in SUPPORTED_EXTS
        )
    raise FileNotFoundError(f"Input path does not exist: {target}")


def _draw_debug_overlay(
    image: Image.Image,
    panels: List[PanelRegion],
    records: List[Dict[str, Any]],
    out_path: Path,
) -> None:
    canvas = image.copy()
    draw = ImageDraw.Draw(canvas)
    font = _load_badge_font(18)
    panel_font = _load_badge_font(20)

    # 1. Draw split panel boundaries first (cyan/teal)
    panel_color = (0, 165, 205)
    for p in panels:
        px1, py1, px2, py2 = p.bbox
        draw.rectangle([px1, py1, px2, py2], outline=panel_color, width=4)
        plabel = f"P{p.order}"
        ptb = draw.textbbox((px1 + 4, py1 + 4), plabel, font=panel_font)
        draw.rectangle([ptb[0] - 4, ptb[1] - 2, ptb[2] + 4, ptb[3] + 2], fill=panel_color)
        draw.text((px1 + 4, py1 + 4), plabel, font=panel_font, fill=(255, 255, 255))

    # 2. Draw bubbles & reading order badges
    for rec in records:
        x1, y1, x2, y2 = rec["bbox"]
        needs_review = rec["needs_review"]
        btype = rec["bubble_type"]

        if needs_review:
            color = (230, 120, 20)
        elif btype == "speech":
            color = (25, 165, 90)
        else:
            color = (60, 120, 230)

        draw.rectangle([x1, y1, x2, y2], outline=color, width=3)

        for rx1, ry1, rx2, ry2 in rec.get("text_regions", []):
            draw.rectangle([rx1, ry1, rx2, ry2], outline=(210, 50, 130), width=1)

        reasons = rec.get("review_reasons") or []
        flag = f" [! {','.join(reasons)}]" if needs_review and reasons else (" [!]" if needs_review else "")
        p_tag = f"P{rec['panel_order']}:" if rec.get("panel_order") else ""
        label = f"#{rec['reading_order']} ({p_tag}{btype}){flag}"
        tb = draw.textbbox((x1, max(0, y1 - 24)), label, font=font)
        pad = 3
        draw.rectangle(
            [tb[0] - pad, tb[1] - pad, tb[2] + pad, tb[3] + pad],
            fill=color,
        )
        draw.text((x1, max(0, y1 - 24)), label, font=font, fill=(255, 255, 255))

    canvas.save(out_path, format="PNG")
    canvas.close()


def process_image(
    img_path: Path,
    det_provider: OgkaluRTDetrOnnxProvider,
    ocr_provider: MangaOcrOnnxProvider,
    out_dir: Path,
    direction: str,
    source_language: str,
    low_det_threshold: float,
    low_ocr_threshold: float,
    low_res_threshold: int,
    xy_cut_enabled: bool,
    panel_min_size: int,
    panel_gutter_min_w: int,
    panel_gutter_min_ratio: float,
    panel_gutter_floor_px: int,
    panel_white_thresh: int,
    panel_black_thresh: int,
    panel_gutter_max_std: float,
    panel_gutter_ratio: float,
    panel_relaxed_ratio: float,
    panel_relaxed_contig_ratio: float,
    allow_relaxed_split: bool,
    tile_trigger_h: int,
    tile_h: int,
    tile_overlap: int,
) -> Dict[str, Any]:
    t_start = time.perf_counter()
    try:
        with Image.open(img_path) as raw:
            rgb = ImageOps.exif_transpose(raw).convert("RGB")
    except Exception as exc:
        return {
            "file": str(img_path),
            "error": f"Failed to open image: {exc}",
        }

    try:
        w, h = rgb.size
        low_res_warning = check_low_resolution_warning(w, h, low_res_threshold)

        tiles = compute_tile_windows(
            w, h, trigger_height=tile_trigger_h, tile_height=tile_h, overlap=tile_overlap
        )

        t_det0 = time.perf_counter()
        raw_items: List[TileDetectionItem] = []
        for tile in tiles:
            t_img = crop_tile_image(rgb, tile)
            try:
                regs = det_provider.detect(t_img)
            finally:
                if t_img is not rgb:
                    t_img.close()
            for r in regs:
                raw_items.append(
                    TileDetectionItem(
                        bbox=map_tile_bbox_to_original(r.bbox, tile),
                        region_type=r.region_type,
                        score=r.score,
                        tile_index=tile.index,
                        clipped=is_box_clipped_at_internal_boundary(r.bbox, tile, h),
                    )
                )
        merged = merge_tile_detections(raw_items)
        grouped = group_detector_regions(
            [{"bbox": list(m.bbox), "region_type": m.region_type, "score": m.score} for m in merged],
            reading_direction=direction,
            default_lang="ja" if source_language == "auto" else source_language,
        )
        t_det = time.perf_counter() - t_det0

        bubble_boxes = [g.bubble_bbox or g.bbox for g in grouped]

        # Non-AI recursive XY-cut panel splitting with bubble bbox exclusion & fail-safe fallback
        t_panel0 = time.perf_counter()
        split_res = split_panels_xy_cut(
            rgb,
            reading_direction=direction,
            enabled=xy_cut_enabled,
            ignore_bboxes=bubble_boxes,
            min_panel_size=panel_min_size,
            min_gutter_width=panel_gutter_min_w,
            min_gutter_width_ratio=panel_gutter_min_ratio,
            min_gutter_floor_px=panel_gutter_floor_px,
            white_threshold=panel_white_thresh,
            black_threshold=panel_black_thresh,
            gutter_std_threshold=panel_gutter_max_std,
            gutter_ratio=panel_gutter_ratio,
            allow_relaxed=allow_relaxed_split,
            relaxed_gutter_ratio=panel_relaxed_ratio,
            relaxed_min_contiguous_ratio=panel_relaxed_contig_ratio,
        )
        t_panel = time.perf_counter() - t_panel0

        use_panels_for_order = (not split_res.used_fallback) and bool(split_res.panels) and split_res.confidence == "strict"
        assigned_panels = (
            assign_bubbles_to_panels(bubble_boxes, split_res.panels)
            if (not split_res.used_fallback and split_res.panels)
            else [None] * len(grouped)
        )
        panel_order_map = (
            {p.panel_id: p.order for p in split_res.panels}
            if use_panels_for_order
            else None
        )

        t_ocr0 = time.perf_counter()
        records: List[Dict[str, Any]] = []
        all_texts: List[str] = []
        ocr_meta: List[Tuple[str, float, List[str], bool]] = []
        for i, g in enumerate(grouped):
            texts: List[str] = []
            confs: List[float] = []
            orients: List[str] = []
            for rb in g.text_regions:
                x1 = max(0, int(round(rb[0])))
                y1 = max(0, int(round(rb[1])))
                x2 = min(w, int(round(rb[2])))
                y2 = min(h, int(round(rb[3])))
                if x2 <= x1 or y2 <= y1:
                    continue
                crop = rgb.crop((x1, y1, x2, y2)).convert("RGB")
                try:
                    res = ocr_provider.recognize(crop, lang_hint="ja")
                finally:
                    crop.close()
                if res.text:
                    texts.append(res.text)
                confs.append(res.confidence)
                orients.append(res.orientation)

            joined = "\n".join(texts).strip()
            ocr_conf = (sum(confs) / len(confs)) if confs else 0.0
            suspect = is_ocr_text_suspect(joined, crop_boxes=g.text_regions or [g.bubble_bbox or g.bbox])
            ocr_meta.append((joined, ocr_conf, orients, suspect))
        t_ocr = time.perf_counter() - t_ocr0

        nodes = [
            ReadingOrderNode(
                item_id=str(i),
                bbox=g.bubble_bbox or g.bbox,
                panel_id=assigned_panels[i].panel_id if (assigned_panels[i] and use_panels_for_order) else None,
                bubble_type=g.bubble_type,
                ocr_confidence=ocr_meta[i][1],
                ocr_text=ocr_meta[i][0],
                ocr_suspect=ocr_meta[i][3],
                panel_bbox=assigned_panels[i].bbox if (assigned_panels[i] and use_panels_for_order) else None,
            )
            for i, g in enumerate(grouped)
        ]
        order_map = compute_reading_order(
            nodes,
            reading_direction=direction,
            page_width=w,
            page_height=h,
            panel_order=panel_order_map,
            low_ocr_confidence_threshold=low_ocr_threshold,
        )

        for i, g in enumerate(grouped):
            joined, ocr_conf, orients, _ = ocr_meta[i]
            review_reasons = compute_review_reasons(
                bubble_type=g.bubble_type,
                source_class=g.source_class,
                det_confidence=g.confidence,
                is_manual_bubble=False,
                ocr_text=joined,
                ocr_confidence=ocr_conf,
                ocr_is_manual_edit=False,
                ocr_status="valid",
                low_det_threshold=low_det_threshold,
                low_ocr_threshold=low_ocr_threshold,
                crop_boxes=g.text_regions or [g.bubble_bbox or g.bbox],
            )
            needs_review = bool(review_reasons)
            all_texts.append(joined)
            matched_panel = assigned_panels[i]
            records.append(
                {
                    "reading_order": order_map[str(i)],
                    "panel_id": matched_panel.panel_id if matched_panel else None,
                    "panel_order": matched_panel.order if matched_panel else None,
                    "bubble_type": g.bubble_type,
                    "source_class": g.source_class,
                    "bbox": [round(v, 1) for v in (g.bubble_bbox or g.bbox)],
                    "text_regions": [[round(v, 1) for v in rb] for rb in g.text_regions],
                    "det_confidence": round(g.confidence, 4),
                    "ocr_text": joined,
                    "ocr_confidence": round(ocr_conf, 4),
                    "orientation": g.orientation_hint if g.orientation_hint != "unknown" else (orients[0] if orients else "unknown"),
                    "needs_review": needs_review,
                    "review_reasons": review_reasons,
                }
            )

        records.sort(key=lambda r: r["reading_order"])
        lang_res = infer_page_language_from_ocr(all_texts, configured_source_language=source_language)
        total_s = time.perf_counter() - t_start

        stem = img_path.stem
        out_img = out_dir / f"{stem}_debug.png"
        out_json = out_dir / f"{stem}_result.json"
        out_fixture = out_dir / f"{stem}_coords_fixture.json"

        _draw_debug_overlay(rgb, split_res.panels, records, out_img)

        panels_payload = [
            {"panel_id": p.panel_id, "order": p.order, "bbox": list(p.bbox)}
            for p in split_res.panels
        ]

        report = {
            "file": str(img_path),
            "width": w,
            "height": h,
            "tiles": len(tiles),
            "detector_variant": det_provider.model_filename,
            "input_size": det_provider.input_size,
            "low_detection_score_threshold": low_det_threshold,
            "low_ocr_confidence_threshold": low_ocr_threshold,
            "low_resolution": low_res_warning is not None,
            "low_resolution_warning": low_res_warning,
            "panel_split_used": not split_res.used_fallback,
            "panel_split_fallback": split_res.used_fallback,
            "panel_split_reason": split_res.fallback_reason,
            "panel_split_confidence": split_res.confidence,
            "panels": panels_payload,
            "detected_source_language": lang_res.detected_language,
            "language_warning": lang_res.warning,
            "timings_s": {
                "detect": round(t_det, 3),
                "panel_split": round(t_panel, 3),
                "ocr": round(t_ocr, 3),
                "total": round(total_s, 3),
            },
            "peak_rss_mb": round(_get_rss_mb(), 1),
            "bubble_count": len(records),
            "needs_review_count": sum(1 for r in records if r["needs_review"]),
            "bubbles": records,
        }
        out_json.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

        # Pure coordinate-only test fixture (NO image data or private image paths)
        coords_fixture = {
            "name": f"{stem}_{direction}",
            "width": w,
            "height": h,
            "reading_direction": direction,
            "panel_split_fallback": split_res.used_fallback,
            "panels": panels_payload,
            "bubbles": [
                {
                    "id": f"b{r['reading_order']:02d}",
                    "bbox": r["bbox"],
                    "bubble_type": r["bubble_type"],
                    "panel_id": r["panel_id"],
                    "expected_reading_order": r["reading_order"],
                }
                for r in records
            ],
        }
        out_fixture.write_text(json.dumps(coords_fixture, ensure_ascii=False, indent=2), encoding="utf-8")
        return report
    finally:
        rgb.close()


def main() -> int:
    settings = get_settings()
    parser = argparse.ArgumentParser(
        description="Run real M2a pipeline locally and save visual + JSON + coordinate fixture outputs to debug_output/."
    )
    parser.add_argument("target", type=Path, help="Path to an image file or directory of images")
    parser.add_argument(
        "--variant",
        choices=list(VARIANT_MAP.keys()),
        default=settings.DETECTION_MODEL_VARIANT if settings.DETECTION_MODEL_VARIANT in VARIANT_MAP else "fp32",
        help="Detector ONNX variant (default from .env / fp32)",
    )
    parser.add_argument(
        "--input-size",
        type=int,
        default=settings.DETECTION_INPUT_SIZE,
        help="Detector input resolution (default: 640)",
    )
    parser.add_argument("--conf", type=float, default=settings.DETECTION_CONFIDENCE_THRESHOLD)
    parser.add_argument("--direction", choices=["rtl", "ltr"], default="rtl")
    parser.add_argument("--lang", default=settings.DEFAULT_SOURCE_LANGUAGE, help="Source language ('ja' or experimental 'auto')")
    parser.add_argument("--no-panel-split", action="store_true", help="Disable non-AI XY-cut panel splitting")
    parser.add_argument("--output-dir", type=Path, default=REPO_ROOT / "debug_output")
    args = parser.parse_args()

    images = _collect_images(args.target)
    if not images:
        print(f"No supported images found in {args.target}")
        return 1

    args.output_dir.mkdir(parents=True, exist_ok=True)
    model_filename = VARIANT_MAP[args.variant]

    det_provider = OgkaluRTDetrOnnxProvider(
        model_dir=settings.MODELS_ROOT / "detection" / "ogkalu-comic-text-and-bubble-detector",
        model_filename=model_filename,
        conf_threshold=args.conf,
        input_size=args.input_size,
        intra_op_num_threads=settings.ORT_INTRA_OP_THREADS,
    )
    ocr_provider = MangaOcrOnnxProvider(
        model_dir=settings.MODELS_ROOT / "ocr" / "mayocream-manga-ocr-onnx",
        intra_op_num_threads=settings.ORT_INTRA_OP_THREADS,
    )

    if not det_provider.healthcheck().model_downloaded or not ocr_provider.healthcheck().model_downloaded:
        print("Models not downloaded. Run: backend\\.venv\\Scripts\\python.exe scripts\\download_models.py")
        return 1

    t0 = time.perf_counter()
    det_provider._ensure_loaded()
    ocr_provider._ensure_loaded()
    print(f"Loaded detector={model_filename} (@{args.input_size}) + manga-ocr-onnx in {time.perf_counter() - t0:.2f}s")

    xy_cut_enabled = settings.ENABLE_XY_CUT_PANEL_SPLIT and not args.no_panel_split

    summaries: List[Dict[str, Any]] = []
    for img_path in images:
        res = process_image(
            img_path=img_path,
            det_provider=det_provider,
            ocr_provider=ocr_provider,
            out_dir=args.output_dir,
            direction=args.direction,
            source_language=args.lang,
            low_det_threshold=settings.LOW_DETECTION_SCORE_THRESHOLD,
            low_ocr_threshold=settings.LOW_OCR_CONFIDENCE_THRESHOLD,
            low_res_threshold=settings.LOW_RESOLUTION_LONG_EDGE_THRESHOLD,
            xy_cut_enabled=xy_cut_enabled,
            panel_min_size=settings.PANEL_MIN_SIZE_PX,
            panel_gutter_min_w=settings.PANEL_GUTTER_MIN_WIDTH_PX,
            panel_gutter_min_ratio=settings.PANEL_GUTTER_MIN_WIDTH_RATIO,
            panel_gutter_floor_px=settings.PANEL_GUTTER_MIN_PX_FLOOR,
            panel_white_thresh=settings.PANEL_WHITE_THRESHOLD,
            panel_black_thresh=settings.PANEL_BLACK_THRESHOLD,
            panel_gutter_max_std=settings.PANEL_GUTTER_MAX_STD,
            panel_gutter_ratio=settings.PANEL_GUTTER_RATIO,
            panel_relaxed_ratio=settings.PANEL_RELAXED_GUTTER_RATIO,
            panel_relaxed_contig_ratio=settings.PANEL_RELAXED_MIN_CONTIGUOUS_RATIO,
            allow_relaxed_split=settings.ENABLE_RELAXED_PANEL_SPLIT,
            tile_trigger_h=settings.TILE_TRIGGER_HEIGHT,
            tile_h=settings.TILE_HEIGHT,
            tile_overlap=settings.TILE_OVERLAP,
        )
        summaries.append(res)
        if "error" in res:
            print(f"\n[SKIP] {img_path.name}: {res['error']}")
            continue

        panel_info = (
            f"panels={len(res['panels'])} [{res.get('panel_split_confidence', 'strict')}]"
            if res["panel_split_used"]
            else f"panels=FALLBACK({res['panel_split_reason']})"
        )
        print(
            f"\n=== {img_path.name} ({res['width']}x{res['height']}, tiles={res['tiles']}, {panel_info}) "
            f"| detect={res['timings_s']['detect']}s, panel={res['timings_s']['panel_split']}s, "
            f"ocr={res['timings_s']['ocr']}s, total={res['timings_s']['total']}s | RSS={res['peak_rss_mb']} MB ==="
        )
        if res["low_resolution_warning"]:
            print(f"  [WARNING] {res['low_resolution_warning']}")
        print(f"{'#':>2} | {'panel':>5} | {'type':8} | {'class':18} | {'det':>5} | {'ocr':>5} | {'rev':>3} | {'reasons':24} | text")
        print("-" * 114)
        for b in res["bubbles"]:
            flag = "YES" if b["needs_review"] else "no"
            p_str = f"P{b['panel_order']}" if b.get("panel_order") else "-"
            reasons_str = ",".join(b.get("review_reasons") or []) or "-"
            preview = b["ocr_text"].replace("\n", " / ")
            print(
                f"{b['reading_order']:>2} | {p_str:>5} | {b['bubble_type']:8} | {b['source_class']:18} | "
                f"{b['det_confidence']:>5.2f} | {b['ocr_confidence']:>5.2f} | {flag:>3} | {reasons_str:24} | {preview}"
            )

    (args.output_dir / "summary.json").write_text(
        json.dumps(summaries, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"\nSaved annotated PNGs, JSON reports, and coordinate fixtures to: {args.output_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
