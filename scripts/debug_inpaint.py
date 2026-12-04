r"""
Manual local debug & benchmark tool for M3 mask generation + classification + objective preservation metrics.

Writes before/after/mask/overlay PNGs and JSON metrics reports into `debug_output/` (gitignored)
and measures per-bubble ring_std, dominant_ratio, mask_bbox_ratio, border_preserved_ratio,
panel_preserved_ratio, changed_outside_mask, risk skips, duration_ms, and peak RSS.

Usage:
    backend\.venv\Scripts\python.exe scripts\debug_inpaint.py <image_or_dir>
    backend\.venv\Scripts\python.exe scripts\debug_inpaint.py test_samples\real --method auto --dilate 4 --include-types speech,narration,unknown,sfx
    backend\.venv\Scripts\python.exe scripts\debug_inpaint.py test_samples\real --no-skip-high-risk
    backend\.venv\Scripts\python.exe scripts\debug_inpaint.py --synthetic-benchmark
"""

from __future__ import annotations

import argparse
import gc
import json
import os
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional
import numpy as np
import psutil
from PIL import Image, ImageDraw, ImageOps

REPO_ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = REPO_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.config import Settings, get_settings  # noqa: E402
from app.engines.bubble_grouping import group_detector_regions  # noqa: E402
from app.engines.inpainting import (  # noqa: E402
    measure_page_structural_preservation,
    run_bubble_inpaint_on_crop,
)
from app.services.bubble_service import _bbox_stays_within_bubble  # noqa: E402
from app.engines.tiling import (  # noqa: E402
    TileDetectionItem,
    compute_tile_windows,
    crop_tile_image,
    is_box_clipped_at_internal_boundary,
    map_tile_bbox_to_original,
    merge_tile_detections,
)
from app.providers.detection.rtdetr_onnx import OgkaluRTDetrOnnxProvider  # noqa: E402
from app.providers.inpainting.opencv_inpaint import OpenCVInpaintProvider  # noqa: E402


SUPPORTED_EXTS = {".png", ".jpg", ".jpeg", ".webp"}


def _get_rss_mb() -> float:
    return psutil.Process(os.getpid()).memory_info().rss / (1024 * 1024)


def _configure_stdio() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")


def _collect_images(target: Path) -> List[Path]:
    if target.is_file():
        return [target]
    if target.is_dir():
        return sorted(
            p for p in target.iterdir()
            if p.is_file() and p.suffix.lower() in SUPPORTED_EXTS
        )
    raise FileNotFoundError(f"Input path does not exist: {target}")


def _detect_bubbles(
    rgb: Image.Image,
    detector: OgkaluRTDetrOnnxProvider,
    settings: Settings,
) -> List[Dict[str, Any]]:
    tiles = compute_tile_windows(
        rgb.width,
        rgb.height,
        trigger_height=settings.TILE_TRIGGER_HEIGHT,
        tile_height=settings.TILE_HEIGHT,
        overlap=settings.TILE_OVERLAP,
    )
    raw_items: List[TileDetectionItem] = []
    for tile in tiles:
        crop = crop_tile_image(rgb, tile)
        try:
            regs = detector.detect(crop)
        finally:
            if crop is not rgb:
                crop.close()
        for reg in regs:
            clipped = is_box_clipped_at_internal_boundary(
                reg.bbox, tile, full_height=rgb.height, margin=6.0
            )
            raw_items.append(
                TileDetectionItem(
                    bbox=map_tile_bbox_to_original(reg.bbox, tile),
                    region_type=reg.region_type,
                    score=reg.score,
                    tile_index=tile.index,
                    clipped=clipped,
                    metadata=reg.metadata,
                )
            )
    merged = merge_tile_detections(raw_items)
    logical = group_detector_regions(
        [{"bbox": list(m.bbox), "region_type": m.region_type, "score": m.score} for m in merged],
        reading_direction="rtl",
        default_lang="ja",
    )
    return [
        {
            "id": f"b_{i:03d}",
            "bubble_type": lb.bubble_type,
            "source_class": lb.source_class,
            "geometry": {
                "bbox": list(lb.bbox),
                "bubble_bbox": list(lb.bubble_bbox) if lb.bubble_bbox else None,
                "text_regions": [list(r) for r in lb.text_regions],
                "source_class": lb.source_class,
            },
        }
        for i, lb in enumerate(logical, start=1)
    ]


def _run_on_image(
    image_path: Path,
    *,
    detector: OgkaluRTDetrOnnxProvider,
    inpaint_provider: OpenCVInpaintProvider,
    settings: Settings,
    out_dir: Path,
    method: str,
    dilate_px: int,
    include_types: set[str],
    skip_high_risk: bool = True,
    predefined_bubbles: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    out_dir.mkdir(parents=True, exist_ok=True)
    rss_start = _get_rss_mb()
    peak_rss = rss_start
    t_total_start = time.perf_counter()

    with Image.open(image_path) as raw:
        rgb = ImageOps.exif_transpose(raw).convert("RGB")

    t_det_start = time.perf_counter()
    bubbles = predefined_bubbles if predefined_bubbles is not None else _detect_bubbles(rgb, detector, settings)
    det_ms = (time.perf_counter() - t_det_start) * 1000.0
    peak_rss = max(peak_rss, _get_rss_mb())

    work_img = rgb.copy()
    work_mask = Image.new("L", rgb.size, 0)
    overlay_img = rgb.copy()
    draw = ImageDraw.Draw(overlay_img, "RGBA")

    rows: List[Dict[str, Any]] = []
    t_inp_start = time.perf_counter()
    for b in bubbles:
        btype = b["bubble_type"]
        if btype not in include_types:
            rows.append(
                {
                    "id": b["id"],
                    "bubble_type": btype,
                    "source_class": b.get("source_class"),
                    "region_class": "-",
                    "method": "skipped_type",
                    "quality_flag": "skipped",
                    "ring_std": 0.0,
                    "ring_mad": 0.0,
                    "raw_ring_std": 0.0,
                    "raw_dominant_ratio": 1.0,
                    "ring_trimmed_ratio": 0.0,
                    "ellipse_applied": False,
                    "dominant_ratio": 1.0,
                    "edge_density": 0.0,
                    "mask_px": 0,
                    "mask_bbox_ratio": 0.0,
                    "border_preserved_ratio": None,
                    "panel_preserved_ratio": None,
                    "interior_method": "none",
                    "skipped_for_risk": False,
                    "risk_reasons": [],
                    "duration_ms": 0.0,
                }
            )
            continue

        analyzed, composited_crop, method_used, quality_flag, reason, elapsed_ms = (
            run_bubble_inpaint_on_crop(
                rgb,
                b["geometry"],
                btype,
                inpaint_provider,
                settings,
                requested_method=method,
                dilate_px=dilate_px,
                skip_high_risk=skip_high_risk,
                check_post_border_loss=True,
            )
        )
        peak_rss = max(peak_rss, _get_rss_mb())

        if analyzed is not None:
            mask_px = int(np.count_nonzero(analyzed.mask_crop))
            if composited_crop is not None and mask_px > 0 and not analyzed.skipped_for_risk:
                cx1, cy1, cx2, cy2 = analyzed.crop_box
                prev_crop = np.asarray(work_img.crop((cx1, cy1, cx2, cy2)).convert("RGB"), dtype=np.uint8)
                comp_arr = np.asarray(composited_crop, dtype=np.uint8)
                m_bool = analyzed.mask_crop > 0
                merged_crop = prev_crop.copy()
                merged_crop[m_bool] = comp_arr[m_bool]
                m_img = Image.fromarray(merged_crop, mode="RGB")
                work_img.paste(m_img, (cx1, cy1))
                m_img.close()
                composited_crop.close()

                prev_m = work_mask.crop((cx1, cy1, cx2, cy2))
                merged = np.maximum(np.asarray(prev_m, dtype=np.uint8), analyzed.mask_crop)
                prev_m.close()
                m_pil = Image.fromarray(merged, mode="L")
                work_mask.paste(m_pil, (cx1, cy1))
                m_pil.close()
            elif composited_crop is not None:
                composited_crop.close()

            bbox = b["geometry"]["bbox"]
            color = (
                (234, 88, 12, 230)
                if analyzed.skipped_for_risk
                else (220, 38, 38, 220)
                if quality_flag == "needs_review"
                else (22, 163, 74, 220)
            )
            draw.rectangle(bbox, outline=color, width=3)
            rows.append(
                {
                    "id": b["id"],
                    "bubble_type": btype,
                    "source_class": b.get("source_class"),
                    "has_bubble_bbox": b["geometry"].get("bubble_bbox") is not None,
                    "region_class": analyzed.metrics.region_class,
                    "method": method_used,
                    "quality_flag": quality_flag,
                    "reason": reason,
                    "ring_std": analyzed.metrics.ring_std,
                    "ring_mad": analyzed.metrics.ring_mad,
                    "raw_ring_std": analyzed.metrics.raw_ring_std,
                    "raw_dominant_ratio": analyzed.metrics.raw_dominant_ratio,
                    "ring_trimmed_ratio": analyzed.metrics.ring_trimmed_ratio,
                    "ellipse_applied": analyzed.metrics.ellipse_applied,
                    "dominant_ratio": analyzed.metrics.dominant_ratio,
                    "edge_density": analyzed.metrics.edge_density,
                    "mask_px": 0 if analyzed.skipped_for_risk else mask_px,
                    "mask_bbox_ratio": analyzed.metrics.mask_bbox_ratio,
                    "border_preserved_ratio": analyzed.border_preserved_ratio,
                    "panel_preserved_ratio": analyzed.panel_preserved_ratio,
                    "residual_dark_px": analyzed.residual_dark_px,
                    "residual_roi_px": analyzed.residual_roi_px,
                    "residual_text_ratio": analyzed.residual_text_ratio,
                    "interior_method": analyzed.interior_method,
                    "skipped_for_risk": analyzed.skipped_for_risk,
                    "reverted_due_to_risk": analyzed.reverted_due_to_risk,
                    "risk_reasons": list(analyzed.risk_reasons),
                    "duration_ms": elapsed_ms,
                }
            )
    inpaint_total_ms = (time.perf_counter() - t_inp_start) * 1000.0
    total_ms = (time.perf_counter() - t_total_start) * 1000.0
    peak_rss = max(peak_rss, _get_rss_mb())

    rgb_arr = np.asarray(rgb, dtype=np.uint8)
    after_arr = np.asarray(work_img, dtype=np.uint8)
    mask_arr = np.asarray(work_mask, dtype=np.uint8)
    target_bubbles_for_eval = [b for b in bubbles if b["bubble_type"] in include_types]
    page_metrics = measure_page_structural_preservation(
        rgb_arr, after_arr, mask_arr, target_bubbles_for_eval
    )
    risk_skipped_rows = [r for r in rows if r.get("skipped_for_risk")]

    stem = image_path.stem
    img_w, img_h = rgb.size
    rgb.save(out_dir / f"{stem}_before.png", format="PNG")
    work_img.save(out_dir / f"{stem}_after.png", format="PNG")
    work_mask.save(out_dir / f"{stem}_mask.png", format="PNG")
    overlay_img.save(out_dir / f"{stem}_overlay.png", format="PNG")

    rgb.close()
    work_img.close()
    work_mask.close()
    overlay_img.close()
    gc.collect()

    report = {
        "image": str(image_path),
        "size": [img_w, img_h],
        "detect_ms": round(det_ms, 2),
        "inpaint_ms": round(inpaint_total_ms, 2),
        "total_ms": round(total_ms, 2),
        "rss_start_mb": round(rss_start, 2),
        "peak_rss_mb": round(peak_rss, 2),
        "changed_outside_mask": page_metrics["changed_outside_mask"],
        "border_preserved_ratio": page_metrics["border_preserved_ratio"],
        "panel_preserved_ratio": page_metrics["panel_preserved_ratio"],
        "residual_dark_px": page_metrics["residual_dark_px"],
        "residual_roi_px": page_metrics["residual_roi_px"],
        "residual_text_ratio": page_metrics["residual_text_ratio"],
        "risk_skipped_count": len(risk_skipped_rows),
        "risk_skipped_ids": [r["id"] for r in risk_skipped_rows],
        "rows": rows,
    }
    (out_dir / f"{stem}_inpaint_report.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    print(
        f"\n=== {image_path.name} (detect={det_ms:.1f}ms, inpaint={inpaint_total_ms:.1f}ms, "
        f"border={page_metrics['border_preserved_ratio']*100:.2f}%, "
        f"panel={page_metrics['panel_preserved_ratio']*100:.2f}%, "
        f"res_text={page_metrics['residual_text_ratio']*100:.2f}% ({page_metrics['residual_dark_px']}/{page_metrics['residual_roi_px']}), "
        f"outside_mask={page_metrics['changed_outside_mask']}, "
        f"risk_skipped={len(risk_skipped_rows)}, peak_rss={peak_rss:.1f}MB) ==="
    )
    print(
        f"{'ID':<7} {'Type':<9} {'Src':<16} {'Class':<15} {'Method':<13} {'IntM':<14} "
        f"{'Flag':<12} {'MaskPx':>6} {'M/Box%':>6} {'Bord%':>6} {'Pan%':>6} {'Res%':>6} {'Risk'}"
    )
    print("-" * 148)
    for r in rows:
        b_pct = f"{r['border_preserved_ratio']*100:5.1f}%" if r.get("border_preserved_ratio") is not None else "    --"
        p_pct = f"{r['panel_preserved_ratio']*100:5.1f}%" if r.get("panel_preserved_ratio") is not None else "    --"
        res_pct = f"{r['residual_text_ratio']*100:5.1f}%" if r.get("residual_roi_px", 0) > 0 else "    --"
        risk_str = ",".join(r.get("risk_reasons") or []) if r.get("skipped_for_risk") else ("warn:" + ",".join(r.get("risk_reasons") or []) if r.get("risk_reasons") else "-")
        print(
            f"{r['id']:<7} {r['bubble_type']:<9} {str(r.get('source_class') or '-'):<16} "
            f"{r['region_class']:<15} {r['method']:<13} {r.get('interior_method', 'none'):<14} "
            f"{r['quality_flag']:<12} {r['mask_px']:>6d} {r.get('mask_bbox_ratio', 0.0)*100:>5.1f}% "
            f"{b_pct:>6} {p_pct:>6} {res_pct:>6} {risk_str}"
        )
    return report


def _build_settings_from_args(args: argparse.Namespace) -> Settings:
    settings = get_settings().model_copy()
    if args.uniform_white_luma is not None:
        settings.INPAINT_UNIFORM_WHITE_MIN_LUMA = args.uniform_white_luma
    if args.uniform_max_std is not None:
        settings.INPAINT_UNIFORM_MAX_STD = args.uniform_max_std
    if args.uniform_max_mad is not None:
        settings.INPAINT_UNIFORM_MAX_MAD = args.uniform_max_mad
    if args.uniform_min_dom is not None:
        settings.INPAINT_UNIFORM_MIN_DOMINANT_RATIO = args.uniform_min_dom
    if args.uniform_dom_tol is not None:
        settings.INPAINT_UNIFORM_DOMINANT_TOL = args.uniform_dom_tol
    if args.simple_max_std is not None:
        settings.INPAINT_SIMPLE_MAX_STD = args.simple_max_std
    if args.simple_min_dom is not None:
        settings.INPAINT_SIMPLE_MIN_DOMINANT_RATIO = args.simple_min_dom
    if args.complex_min_edge is not None:
        settings.INPAINT_COMPLEX_MIN_EDGE_DENSITY = args.complex_min_edge
    if args.ring_outer_px is not None:
        settings.INPAINT_RING_OUTER_PX = args.ring_outer_px
    if args.max_ring_trim_fraction is not None:
        settings.INPAINT_MAX_RING_TRIM_FRACTION = args.max_ring_trim_fraction
    if args.border_inset_px is not None:
        settings.INPAINT_BUBBLE_BORDER_INSET_PX = args.border_inset_px
    if args.feather_px is not None:
        settings.INPAINT_FEATHER_PX = args.feather_px
    return settings


def _build_region_types_benchmark_image(out_path: Path) -> List[Dict[str, Any]]:
    """Build a synthetic 4-region reference page (white, solid, gradient, screentone)."""
    from PIL import ImageFont
    font_path = REPO_ROOT / "assets" / "fonts" / "NotoSansJP.ttf"
    font = ImageFont.truetype(str(font_path), size=26) if font_path.exists() else ImageFont.load_default()
    img = Image.new("RGB", (900, 900), (245, 245, 245))
    draw = ImageDraw.Draw(img)

    b1 = [50, 50, 380, 380]
    draw.rectangle(b1, fill=(255, 255, 255), outline=(10, 10, 10), width=3)
    draw.text((140, 180), "白い吹き出し", font=font, fill=(10, 10, 10))

    b2 = [460, 50, 820, 380]
    draw.rectangle(b2, fill=(184, 220, 250), outline=(15, 15, 15), width=3)
    draw.text((545, 180), "色付き吹き出し", font=font, fill=(15, 20, 30))

    for y in range(440, 780):
        v = int(95 + (y - 440) * 145 / 340.0)
        draw.line([(50, y), (380, y)], fill=(v, v, v))
    draw.text((130, 590), "グラデ背景", font=font, fill=(15, 15, 15))
    b3 = [100, 540, 330, 680]

    arr = np.asarray(img, dtype=np.uint8).copy()
    yy, xx = np.mgrid[440:780, 460:820]
    checker = (((yy // 3) + (xx // 3)) % 2) == 0
    arr[440:780, 460:820] = np.where(checker[..., None], 225, 130).astype(np.uint8)
    img = Image.fromarray(arr, mode="RGB")
    draw = ImageDraw.Draw(img)
    draw.text((545, 590), "効果音背景!", font=font, fill=(10, 10, 10))
    b4 = [510, 540, 760, 680]

    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path, format="PNG")
    img.close()
    return [
        {"id": "reg_white", "bubble_type": "speech", "geometry": {"bbox": b1, "bubble_bbox": b1, "text_regions": [[110, 150, 340, 250]]}},
        {"id": "reg_solid", "bubble_type": "speech", "geometry": {"bbox": b2, "bubble_bbox": b2, "text_regions": [[520, 150, 770, 250]]}},
        {"id": "reg_grad", "bubble_type": "narration", "geometry": {"bbox": b3, "bubble_bbox": None, "text_regions": [b3]}},
        {"id": "reg_comp", "bubble_type": "speech", "geometry": {"bbox": b4, "bubble_bbox": None, "text_regions": [b4]}},
    ]


def main() -> int:
    _configure_stdio()
    parser = argparse.ArgumentParser(description="Debug & benchmark M3 mask generation + inpainting + preservation metrics.")
    parser.add_argument("target", nargs="?", help="Image file or directory")
    parser.add_argument("--output-dir", default=str(REPO_ROOT / "debug_output" / "inpaint"))
    parser.add_argument("--method", default="auto", choices=["auto", "solid_fill", "opencv_telea", "opencv_ns"])
    parser.add_argument("--dilate", type=int, default=None)
    parser.add_argument("--include-types", default="speech,narration")
    parser.add_argument("--variant", default="fp32", choices=["fp32", "int8", "v4-s_int8"])
    parser.add_argument("--no-skip-high-risk", action="store_true", help="Do not skip high-risk regions in auto mode")
    parser.add_argument("--synthetic-benchmark", action="store_true", help="Run synthetic Pillow benchmark suite")
    parser.add_argument(
        "--manual-perturbation-benchmark",
        action="store_true",
        help="Benchmark Layer 1 + Layer 2 robustness under manual bbox shift/shrink/expand perturbations",
    )
    parser.add_argument("--uniform-white-luma", type=float, default=None)
    parser.add_argument("--uniform-max-std", type=float, default=None)
    parser.add_argument("--uniform-max-mad", type=float, default=None)
    parser.add_argument("--uniform-min-dom", type=float, default=None)
    parser.add_argument("--uniform-dom-tol", type=int, default=None)
    parser.add_argument("--simple-max-std", type=float, default=None)
    parser.add_argument("--simple-min-dom", type=float, default=None)
    parser.add_argument("--complex-min-edge", type=float, default=None)
    parser.add_argument("--ring-outer-px", type=int, default=None)
    parser.add_argument("--max-ring-trim-fraction", type=float, default=None)
    parser.add_argument("--border-inset-px", type=int, default=None)
    parser.add_argument("--feather-px", type=int, default=None)
    args = parser.parse_args()

    settings = _build_settings_from_args(args)
    dilate_px = settings.INPAINT_DEFAULT_DILATE_PX if args.dilate is None else args.dilate
    include_types = {t.strip() for t in args.include_types.split(",") if t.strip()}
    out_dir = Path(args.output_dir)
    skip_high_risk = (args.method == "auto") and settings.INPAINT_SKIP_HIGH_RISK_IN_AUTO and (not args.no_skip_high_risk)

    variant_file = {
        "fp32": "detector.onnx",
        "int8": "detector_int8.onnx",
        "v4-s_int8": "detector-v4-s_int8.onnx",
    }[args.variant]
    det_dir = settings.MODELS_ROOT / "detection" / "ogkalu-comic-text-and-bubble-detector"
    detector = OgkaluRTDetrOnnxProvider(
        model_dir=det_dir,
        model_filename=variant_file,
        conf_threshold=settings.DETECTION_CONFIDENCE_THRESHOLD,
        input_size=settings.DETECTION_INPUT_SIZE,
        intra_op_num_threads=settings.ORT_INTRA_OP_THREADS,
    )
    inpaint_provider = OpenCVInpaintProvider()

    if args.synthetic_benchmark:
        fixtures_dir = REPO_ROOT / "backend" / "tests" / "fixtures" / "synthetic_manga"
        manifest = json.loads((fixtures_dir / "manifest.json").read_text(encoding="utf-8"))
        reg_img_path = out_dir / "synthetic_regions_source.png"
        reg_bubbles = _build_region_types_benchmark_image(reg_img_path)

        page_entries: List[tuple[Path, List[Dict[str, Any]]]] = [(reg_img_path, reg_bubbles)]
        for pmeta in manifest["pages"]:
            p_path = fixtures_dir / pmeta["image_path"]
            if not p_path.exists():
                continue
            pre_bubbles = [
                {
                    "id": f"gt_{i}",
                    "bubble_type": item.get("bubble_type", "speech"),
                    "source_class": "synthetic",
                    "geometry": {
                        "bbox": item["bubble_bbox"],
                        "bubble_bbox": item["bubble_bbox"],
                        "text_regions": item.get("text_boxes", [item["bubble_bbox"]]),
                    },
                }
                for i, item in enumerate(pmeta["bubbles"], start=1)
            ]
            page_entries.append((p_path, pre_bubbles))

        for m in ("auto", "solid_fill", "opencv_telea", "opencv_ns"):
            print(f"\n*** Synthetic Benchmark Method = {m} ***")
            for p_path, pre_bubbles in page_entries:
                _run_on_image(
                    p_path,
                    detector=detector,
                    inpaint_provider=inpaint_provider,
                    settings=settings,
                    out_dir=out_dir / m,
                    method=m,
                    dilate_px=dilate_px,
                    include_types=include_types,
                    skip_high_risk=False,
                    predefined_bubbles=pre_bubbles,
                )

        manga_path = fixtures_dir / "manga_page_01.png"
        if manga_path.exists():
            print("\n*** End-to-End Real Detector + M3 (manga_page_01) ***")
            _run_on_image(
                manga_path,
                detector=detector,
                inpaint_provider=inpaint_provider,
                settings=settings,
                out_dir=out_dir / "e2e",
                method="auto",
                dilate_px=dilate_px,
                include_types=include_types,
                skip_high_risk=skip_high_risk,
            )
        return 0

    if args.manual_perturbation_benchmark:
        return _run_manual_perturbation_benchmark(
            target=Path(args.target) if args.target else None,
            detector=detector,
            inpaint_provider=inpaint_provider,
            settings=settings,
            dilate_px=dilate_px,
            out_dir=out_dir,
        )

    if not args.target:
        parser.error("Provide <target> image/dir or pass --synthetic-benchmark")

    for img_path in _collect_images(Path(args.target)):
        _run_on_image(
            img_path,
            detector=detector,
            inpaint_provider=inpaint_provider,
            settings=settings,
            out_dir=out_dir,
            method=args.method,
            dilate_px=dilate_px,
            include_types=include_types,
            skip_high_risk=skip_high_risk,
        )
    return 0


def _transform_bbox(
    bbox: List[float], iw: int, ih: int, dx1: float, dy1: float, dx2: float, dy2: float
) -> List[float]:
    x1 = max(0.0, min(float(iw - 10), float(bbox[0]) + dx1))
    y1 = max(0.0, min(float(ih - 10), float(bbox[1]) + dy1))
    x2 = max(x1 + 10.0, min(float(iw), float(bbox[2]) + dx2))
    y2 = max(y1 + 10.0, min(float(ih), float(bbox[3]) + dy2))
    return [round(x1, 2), round(y1, 2), round(x2, 2), round(y2, 2)]


def _evaluate_perturbation_variant(
    rgb: Image.Image,
    target_bubbles: List[Dict[str, Any]],
    settings: Settings,
    inpaint_provider: OpenCVInpaintProvider,
    dilate_px: int,
    variant: str,
) -> Dict[str, Any]:
    iw, ih = rgb.size
    orig_arr = np.asarray(rgb, dtype=np.uint8)
    work_img = rgb.copy()
    work_mask = Image.new("L", rgb.size, 0)
    skipped_cnt = 0
    reverted_cnt = 0
    intm_counts: Dict[str, int] = {}
    group_a_skipped_bubbles: List[Dict[str, Any]] = []
    group_a_reasons: Dict[str, int] = {}
    group_b_inpainted_bubbles: List[Dict[str, Any]] = []

    for b in target_bubbles:
        g = dict(b["geometry"])
        ob = list(g["bbox"])
        obb = g.get("bubble_bbox")
        osrc = g.get("source_class")

        if variant == "orig":
            sim_g = g
        else:
            mode, op = variant.rsplit("_", 1)
            if op == "shift6":
                nb = _transform_bbox(ob, iw, ih, 6, 5, 6, 5)
            elif op == "shrink6":
                nb = _transform_bbox(ob, iw, ih, 6, 6, -6, -6)
            elif op == "expand8":
                nb = _transform_bbox(ob, iw, ih, -8, -8, 8, 8)
            else:
                raise ValueError(f"Unsupported perturbation op: {op}")

            if mode == "layer1":
                keep_bb = (
                    obb is not None
                    and _bbox_stays_within_bubble(
                        nb, obb, settings.INPAINT_MANUAL_BUBBLE_MIN_OVERLAP_RATIO
                    )
                )
                sim_g = {
                    "bbox": nb,
                    "bubble_bbox": list(obb) if keep_bb and obb is not None else None,
                    "source_class": osrc if keep_bb else "manual",
                    "text_regions": [nb],
                }
            elif mode == "layer2":
                sim_g = {
                    "bbox": nb,
                    "bubble_bbox": None,
                    "source_class": "manual",
                    "text_regions": [nb],
                }
            else:
                raise ValueError(f"Unsupported perturbation mode: {mode}")

        analyzed, crop_out, _m, _q, _r, _ = run_bubble_inpaint_on_crop(
            rgb,
            sim_g,
            b["bubble_type"],
            inpaint_provider,
            settings,
            requested_method="auto",
            dilate_px=dilate_px,
            skip_high_risk=True,
        )
        if analyzed is None:
            continue
        intm_counts[analyzed.interior_method] = intm_counts.get(analyzed.interior_method, 0) + 1
        if analyzed.skipped_for_risk or analyzed.reverted_due_to_risk:
            if analyzed.skipped_for_risk:
                skipped_cnt += 1
            if analyzed.reverted_due_to_risk:
                reverted_cnt += 1
            group_a_skipped_bubbles.append(b)
            for rr in (
                analyzed.risk_reasons
                or (["reverted_due_to_risk"] if analyzed.reverted_due_to_risk else ["skipped_risk"])
            ):
                group_a_reasons[rr] = group_a_reasons.get(rr, 0) + 1
            continue

        group_b_inpainted_bubbles.append(b)
        if crop_out is not None and np.any(analyzed.mask_crop):
            cx1, cy1, cx2, cy2 = analyzed.crop_box
            prev = np.asarray(work_img.crop((cx1, cy1, cx2, cy2)).convert("RGB"), dtype=np.uint8)
            comp = np.asarray(crop_out, dtype=np.uint8)
            m = analyzed.mask_crop > 0
            merged = prev.copy()
            merged[m] = comp[m]
            work_img.paste(Image.fromarray(merged, "RGB"), (cx1, cy1))
            pm = np.asarray(work_mask.crop((cx1, cy1, cx2, cy2)), dtype=np.uint8)
            work_mask.paste(Image.fromarray(np.maximum(pm, analyzed.mask_crop), "L"), (cx1, cy1))
            crop_out.close()

    after_arr = np.asarray(work_img, dtype=np.uint8)
    mask_arr = np.asarray(work_mask, dtype=np.uint8)
    pm_all = measure_page_structural_preservation(
        orig_arr,
        after_arr,
        mask_arr,
        target_bubbles,
        target_types=("speech", "narration"),
    )
    pm_inpainted = measure_page_structural_preservation(
        orig_arr,
        after_arr,
        mask_arr,
        group_b_inpainted_bubbles,
        target_types=("speech", "narration"),
    )
    work_img.close()
    work_mask.close()
    return {
        "group_a_skipped": {
            "count": len(group_a_skipped_bubbles),
            "skipped_cnt": int(skipped_cnt),
            "reverted_cnt": int(reverted_cnt),
            "reasons": group_a_reasons,
        },
        "group_b_inpainted": {
            "count": len(group_b_inpainted_bubbles),
            "residual_pct": round(pm_inpainted["residual_text_ratio"] * 100.0, 2),
            "residual_dark_px": int(pm_inpainted["residual_dark_px"]),
            "residual_roi_px": int(pm_inpainted["residual_roi_px"]),
        },
        "residual_pct": round(pm_inpainted["residual_text_ratio"] * 100.0, 2),
        "border_pct": round(pm_all["border_preserved_ratio"] * 100.0, 2),
        "panel_pct": round(pm_all["panel_preserved_ratio"] * 100.0, 2),
        "changed_outside_mask": int(pm_all["changed_outside_mask"]),
        "skipped": int(skipped_cnt),
        "reverted": int(reverted_cnt),
        "interior_methods": intm_counts,
    }


def _collect_perturbation_pages(target: Optional[Path]) -> List[tuple[str, Path]]:
    if target is not None:
        return [(p.name, p) for p in _collect_images(target)]
    found: List[tuple[str, Path]] = []
    real_dir = REPO_ROOT / "test_samples" / "real"
    for name in ("robin.jpg", "haclong2.jpg", "tr.webp", "ccjdo.webp"):
        p = real_dir / name
        if p.exists():
            found.append((name, p))
    extra_candidates = [
        ("ichigo.jpg", BACKEND_DIR / "storage" / "projects" / "efbc1856-ba01-42c5-a2be-b30e511089f1" / "chapter_001" / "page_0001" / "original.jpg"),
        ("tora.jpg", BACKEND_DIR / "storage" / "projects" / "bdb165a3-077e-48b6-a702-c8e161820fad" / "chapter_001" / "page_0004" / "original.jpg"),
    ]
    for label, p in extra_candidates:
        if p.exists():
            found.append((label, p))
    return found


def _run_manual_perturbation_benchmark(
    *,
    target: Optional[Path],
    detector: OgkaluRTDetrOnnxProvider,
    inpaint_provider: OpenCVInpaintProvider,
    settings: Settings,
    dilate_px: int,
    out_dir: Path,
) -> int:
    pages = _collect_perturbation_pages(target)
    if not pages:
        print("No input images found for --manual-perturbation-benchmark.")
        return 1

    variants = ("orig", "layer1_shift6", "layer1_shrink6", "layer1_expand8", "layer2_shrink6")
    report: Dict[str, Any] = {}
    all_within_tolerance = True

    for name, img_path in pages:
        with Image.open(img_path) as raw:
            rgb = ImageOps.exif_transpose(raw).convert("RGB")
        try:
            all_bubbles = _detect_bubbles(rgb, detector, settings)
            targets = [
                b for b in all_bubbles
                if b["bubble_type"] in ("speech", "narration")
                and b["geometry"].get("bubble_bbox") is not None
            ]
            print(f"\n=== Perturbation Benchmark: {name} (bubbles={len(targets)}) ===")
            print(f"{'Variant':<16} | {'(b)InpaintedRes%':>16} {'(b)Cnt':>6} | {'(a)RiskSkip':>11} | {'Bord%':>7} | {'Pan%':>7} | {'(a) Reasons / Methods'}")
            page_res: Dict[str, Any] = {}
            orig_metrics: Optional[Dict[str, Any]] = None
            for var in variants:
                m = _evaluate_perturbation_variant(
                    rgb, targets, settings, inpaint_provider, dilate_px, var
                )
                page_res[var] = m
                if var == "orig":
                    orig_metrics = m
                elif orig_metrics is not None and var.startswith("layer1_"):
                    if (
                        abs(m["group_b_inpainted"]["residual_pct"] - orig_metrics["group_b_inpainted"]["residual_pct"]) > 1.0
                        or abs(m["border_pct"] - orig_metrics["border_pct"]) > 1.0
                        or abs(m["panel_pct"] - orig_metrics["panel_pct"]) > 1.0
                        or m["skipped"] != orig_metrics["skipped"]
                    ):
                        all_within_tolerance = False
                ga = m["group_a_skipped"]
                gb = m["group_b_inpainted"]
                print(
                    f"{var:<16} | {gb['residual_pct']:15.2f}% {gb['count']:6d} | "
                    f"{ga['count']:5d} ({ga['reverted_cnt']}r) | "
                    f"{m['border_pct']:6.2f}% | {m['panel_pct']:6.2f}% | {ga['reasons']} {m['interior_methods']}"
                )
            report[name] = page_res
        finally:
            rgb.close()

    out_dir.mkdir(parents=True, exist_ok=True)
    out_json = out_dir / "manual_perturbation_report.json"
    out_json.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nPerturbation report saved -> {out_json} (layer1_within_1pp={all_within_tolerance})")
    return 0 if all_within_tolerance else 2


if __name__ == "__main__":
    raise SystemExit(main())
