"""
Real-page regression harness for XY-cut panel splitting and speech reading order.

Reads expectations from local gitignored ``test_samples/real/expected.json``
(or ``--spec <path>``), runs the full real M2a inference chain
(RT-DETR ONNX + tiling + grouping + XY-cut w/ bubble exclusion + Manga-OCR ONNX +
reading order), verifies expected panel count, fallback/confidence flags, and
speech text reading order, prints a pass/fail summary table, and exits non-zero
if any case fails or is missing on disk.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from PIL import Image

ROOT_DIR = Path(__file__).resolve().parent.parent
BACKEND_DIR = ROOT_DIR / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.config import get_settings  # noqa: E402
from app.engines.bubble_grouping import group_detector_regions  # noqa: E402
from app.engines.panel_split import assign_bubbles_to_panels, split_panels_xy_cut  # noqa: E402
from app.engines.reading_order import ReadingOrderNode, compute_reading_order  # noqa: E402
from app.engines.review_flags import is_ocr_text_suspect  # noqa: E402
from app.engines.tiling import compute_tile_windows, crop_tile_image, merge_tile_detections  # noqa: E402
from app.providers.detection.rtdetr_onnx import OgkaluRTDetrOnnxProvider  # noqa: E402
from app.providers.ocr.manga_ocr_onnx import MangaOcrOnnxProvider  # noqa: E402


def _configure_stdio() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")


def _crop_box(image: Image.Image, box: List[float] | Tuple[float, float, float, float]) -> Image.Image:
    x1 = max(0, int(round(box[0])))
    y1 = max(0, int(round(box[1])))
    x2 = min(image.width, int(round(box[2])))
    y2 = min(image.height, int(round(box[3])))
    if x2 <= x1 or y2 <= y1:
        return image.crop((0, 0, min(1, image.width), min(1, image.height))).convert("RGB")
    return image.crop((x1, y1, x2, y2)).convert("RGB")


def _resolve_case_image(spec_dir: Path, case: Dict[str, Any]) -> Optional[Path]:
    candidates = [case["filename"], *case.get("filename_aliases", [])]
    for name in candidates:
        candidate_path = spec_dir / name
        if candidate_path.is_file():
            return candidate_path
    return None


def _norm_text(text: str) -> str:
    return "".join(text.split())


def _check_speech_sequence(actual_texts: List[str], expected_prefixes: List[str]) -> Tuple[bool, str]:
    if not expected_prefixes:
        return True, "not_checked"
    if len(actual_texts) != len(expected_prefixes):
        return False, f"count {len(actual_texts)} != {len(expected_prefixes)}"

    mismatches: List[str] = []
    for idx, (actual, expected_prefix) in enumerate(zip(actual_texts, expected_prefixes), start=1):
        norm_actual = _norm_text(actual)
        norm_prefix = _norm_text(expected_prefix)
        if not (norm_actual.startswith(norm_prefix) or norm_prefix in norm_actual):
            mismatches.append(f"#{idx}: got '{actual}' vs '{expected_prefix}'")
    if mismatches:
        return False, "; ".join(mismatches[:2])
    return True, f"ok ({len(actual_texts)}/{len(expected_prefixes)})"


def _run_case(
    case: Dict[str, Any],
    image_path: Path,
    detector: OgkaluRTDetrOnnxProvider,
    ocr: MangaOcrOnnxProvider,
    settings: Any,
) -> Dict[str, Any]:
    t0 = time.perf_counter()
    reading_direction = str(case.get("reading_direction") or "rtl").lower()
    lang_hint = "ja" if settings.DEFAULT_SOURCE_LANGUAGE == "auto" else settings.DEFAULT_SOURCE_LANGUAGE

    with Image.open(image_path) as raw:
        raw.load()
        rgb = raw.convert("RGB")

    try:
        tiles = compute_tile_windows(
            rgb.width,
            rgb.height,
            trigger_height=settings.TILE_TRIGGER_HEIGHT,
            tile_height=settings.TILE_HEIGHT,
            overlap=settings.TILE_OVERLAP,
        )
        per_tile_dicts: List[List[Dict[str, Any]]] = []
        for tile in tiles:
            crop = crop_tile_image(rgb, tile)
            try:
                regs = detector.detect(crop)
            finally:
                if crop is not rgb:
                    crop.close()
            per_tile_dicts.append(
                [{"bbox": r.bbox, "region_type": r.region_type, "score": r.score} for r in regs]
            )

        merged_raw = merge_tile_detections(tiles, per_tile_dicts) if len(tiles) > 1 else per_tile_dicts[0]
        grouped = group_detector_regions(
            merged_raw,
            reading_direction=reading_direction,
            default_lang=settings.DEFAULT_SOURCE_LANGUAGE,
        )
        bubble_boxes = [b.bbox for b in grouped]

        split_res = split_panels_xy_cut(
            rgb,
            reading_direction=reading_direction,
            enabled=settings.ENABLE_XY_CUT_PANEL_SPLIT,
            ignore_bboxes=bubble_boxes,
            min_panel_size=settings.PANEL_MIN_SIZE_PX,
            min_gutter_width=settings.PANEL_GUTTER_MIN_WIDTH_PX,
            min_gutter_width_ratio=settings.PANEL_GUTTER_MIN_WIDTH_RATIO,
            min_gutter_floor_px=settings.PANEL_GUTTER_MIN_PX_FLOOR,
            white_threshold=settings.PANEL_WHITE_THRESHOLD,
            black_threshold=settings.PANEL_BLACK_THRESHOLD,
            gutter_std_threshold=settings.PANEL_GUTTER_MAX_STD,
            gutter_ratio=settings.PANEL_GUTTER_RATIO,
            allow_relaxed=settings.ENABLE_RELAXED_PANEL_SPLIT,
            relaxed_gutter_ratio=settings.PANEL_RELAXED_GUTTER_RATIO,
            relaxed_min_contiguous_ratio=settings.PANEL_RELAXED_MIN_CONTIGUOUS_RATIO,
        )

        use_panel_groups = (
            not split_res.used_fallback
            and bool(split_res.panels)
            and split_res.confidence == "strict"
        )
        assigned_panels = assign_bubbles_to_panels(bubble_boxes, split_res.panels) if use_panel_groups else [None] * len(grouped)
        panel_order_map = {p.panel_id: p.order for p in split_res.panels} if use_panel_groups else None

        ocr_rows: List[Tuple[str, float, bool]] = []
        for idx, b in enumerate(grouped):
            regions = b.text_regions or [b.bbox]
            texts: List[str] = []
            confs: List[float] = []
            for rbox in regions:
                crop = _crop_box(rgb, rbox)
                try:
                    ores = ocr.recognize(crop, lang_hint=lang_hint)
                finally:
                    crop.close()
                if ores.text:
                    texts.append(ores.text)
                confs.append(ores.confidence)
            joined_text = "\n".join(texts).strip()
            avg_conf = sum(confs) / len(confs) if confs else 0.0
            suspect = is_ocr_text_suspect(joined_text, crop_boxes=regions)
            ocr_rows.append((joined_text, avg_conf, suspect))

        nodes: List[ReadingOrderNode] = []
        for idx, b in enumerate(grouped):
            panel = assigned_panels[idx]
            text, conf, suspect = ocr_rows[idx]
            nodes.append(
                ReadingOrderNode(
                    item_id=str(idx),
                    bbox=b.bbox,
                    panel_id=panel.panel_id if panel is not None else None,
                    bubble_type=b.bubble_type,
                    ocr_confidence=conf,
                    ocr_text=text,
                    ocr_suspect=suspect,
                    panel_bbox=panel.bbox if panel is not None else None,
                )
            )

        order_map = compute_reading_order(
            nodes,
            reading_direction=reading_direction,
            page_width=rgb.width,
            page_height=rgb.height,
            panel_order=panel_order_map,
            low_ocr_confidence_threshold=settings.LOW_OCR_CONFIDENCE_THRESHOLD,
        )
    finally:
        rgb.close()

    ordered_speech: List[Dict[str, Any]] = []
    for idx, b in enumerate(grouped):
        if b.bubble_type == "speech":
            text, conf, _ = ocr_rows[idx]
            ordered_speech.append(
                {
                    "reading_order": order_map[str(idx)],
                    "panel_id": assigned_panels[idx].panel_id if assigned_panels[idx] is not None else None,
                    "text": text,
                    "ocr_confidence": round(conf, 4),
                    "det_confidence": round(b.confidence, 4),
                }
            )
    ordered_speech.sort(key=lambda item: item["reading_order"])
    speech_texts = [item["text"] for item in ordered_speech]

    got_panels = len(split_res.panels)
    exp_panels = case.get("expected_panels")
    exp_fallback = case.get("expected_fallback")
    exp_conf = case.get("expected_confidence")
    exp_prefixes = case.get("expected_speech_prefixes") or []

    unconfigured = exp_panels is None and exp_fallback is None and exp_conf is None and not exp_prefixes
    failures: List[str] = []
    if exp_panels is not None and got_panels != exp_panels:
        failures.append(f"panels {got_panels} != {exp_panels}")
    if exp_fallback is not None and split_res.used_fallback != exp_fallback:
        failures.append(f"fallback {split_res.used_fallback} != {exp_fallback}")
    if exp_conf is not None and split_res.confidence != exp_conf:
        failures.append(f"confidence {split_res.confidence} != {exp_conf}")
    speech_ok, speech_note = _check_speech_sequence(speech_texts, exp_prefixes)
    if not speech_ok:
        failures.append(f"speech ({speech_note})")

    if unconfigured:
        status = "UNCONFIGURED"
    elif failures:
        status = "FAIL"
    else:
        status = "PASS"

    return {
        "id": case["id"],
        "label": case.get("label", case["id"]),
        "file": str(image_path.relative_to(ROOT_DIR)) if image_path.is_relative_to(ROOT_DIR) else str(image_path),
        "status": status,
        "dimensions": f"{rgb.width}x{rgb.height}",
        "got_panels": got_panels,
        "expected_panels": exp_panels,
        "got_fallback": split_res.used_fallback,
        "expected_fallback": exp_fallback,
        "got_confidence": split_res.confidence,
        "expected_confidence": exp_conf,
        "fallback_reason": split_res.fallback_reason,
        "panels": [{"panel_id": p.panel_id, "order": p.order, "bbox": [round(v, 1) for v in p.bbox]} for p in split_res.panels],
        "speech_check": speech_note,
        "speech_sequence": ordered_speech,
        "failures": failures,
        "elapsed_s": round(time.perf_counter() - t0, 3),
    }


def main() -> int:
    _configure_stdio()
    parser = argparse.ArgumentParser(description="Run panel split + reading order regression on test_samples/real/.")
    parser.add_argument(
        "--spec",
        type=Path,
        default=ROOT_DIR / "test_samples" / "real" / "expected.json",
        help="Path to expected.json spec file (default: test_samples/real/expected.json)",
    )
    parser.add_argument("--variant", choices=["fp32", "int8", "v4-s_int8"], default=None)
    parser.add_argument("--input-size", type=int, default=None)
    parser.add_argument("--json-out", type=Path, default=None, help="Optional JSON summary output path.")
    args = parser.parse_args()

    if not args.spec.is_file():
        print(f"ERROR: Spec file not found: {args.spec}", file=sys.stderr)
        return 2

    spec_data = json.loads(args.spec.read_text(encoding="utf-8"))
    cases = spec_data.get("cases", [])
    if not cases:
        print(f"ERROR: No cases listed in {args.spec}", file=sys.stderr)
        return 2

    settings = get_settings()
    if args.variant:
        settings = settings.model_copy(update={"DETECTION_MODEL_VARIANT": args.variant})
    if args.input_size:
        settings = settings.model_copy(update={"DETECTION_INPUT_SIZE": args.input_size})

    model_filename = settings.resolve_detection_model_filename()
    det_dir = settings.MODELS_ROOT / "detection" / "ogkalu-comic-text-and-bubble-detector"
    ocr_dir = settings.MODELS_ROOT / "ocr" / "mayocream-manga-ocr-onnx"

    detector = OgkaluRTDetrOnnxProvider(
        model_dir=det_dir,
        model_filename=model_filename,
        conf_threshold=settings.DETECTION_CONFIDENCE_THRESHOLD,
        input_size=settings.DETECTION_INPUT_SIZE,
        intra_op_num_threads=settings.ORT_INTRA_OP_THREADS,
        inter_op_num_threads=settings.ORT_INTER_OP_THREADS,
    )
    ocr = MangaOcrOnnxProvider(
        model_dir=ocr_dir,
        intra_op_num_threads=settings.ORT_INTRA_OP_THREADS,
        inter_op_num_threads=settings.ORT_INTER_OP_THREADS,
    )

    for provider_name, prov in (("detector", detector), ("ocr", ocr)):
        hc = prov.healthcheck()
        if not hc.healthy:
            print(f"ERROR: {provider_name} not ready: {hc.message}", file=sys.stderr)
            return 2

    results: List[Dict[str, Any]] = []
    try:
        for case in cases:
            img_path = _resolve_case_image(args.spec.parent, case)
            if img_path is None:
                results.append(
                    {
                        "id": case["id"],
                        "label": case.get("label", case["id"]),
                        "file": case["filename"],
                        "status": "MISSING",
                        "got_panels": None,
                        "expected_panels": case.get("expected_panels"),
                        "got_fallback": None,
                        "expected_fallback": case.get("expected_fallback"),
                        "got_confidence": None,
                        "expected_confidence": case.get("expected_confidence"),
                        "speech_check": "skipped (missing image)",
                        "speech_sequence": [],
                        "failures": [f"file not found in {args.spec.parent}"],
                        "elapsed_s": 0.0,
                    }
                )
                continue

            results.append(_run_case(case, img_path, detector, ocr, settings))
    finally:
        detector.unload()
        ocr.unload()

    print(
        f"Regression config: variant={model_filename}, input_size={settings.DETECTION_INPUT_SIZE}, "
        f"strict_ratio={settings.PANEL_GUTTER_RATIO}, allow_relaxed={settings.ENABLE_RELAXED_PANEL_SPLIT}"
    )
    print("-" * 108)
    print(f"{'Case':<22} {'File':<28} {'Status':<13} {'Panels':<9} {'Fallback':<11} {'Conf':<10} {'Speech':<16}")
    print("-" * 108)
    for row in results:
        panels_s = f"{row['got_panels'] if row['got_panels'] is not None else '-'}" f"/{row['expected_panels'] if row['expected_panels'] is not None else '-'}"
        fb_s = f"{row['got_fallback'] if row['got_fallback'] is not None else '-'}" f"/{row['expected_fallback'] if row['expected_fallback'] is not None else '-'}"
        cf_s = f"{row['got_confidence'] or '-'}" f"/{row['expected_confidence'] or '-'}"
        print(
            f"{row['id']:<22} {Path(row['file']).name:<28} {row['status']:<13} "
            f"{panels_s:<9} {fb_s:<11} {cf_s:<10} {row['speech_check']:<16}"
        )
    print("-" * 108)

    for row in results:
        if row["speech_sequence"]:
            print(f"\n[{row['id']}] speech sequence ({len(row['speech_sequence'])} lines):")
            for item in row["speech_sequence"]:
                print(
                    f"  #{item['reading_order']} [{item['panel_id'] or 'no_panel'}] "
                    f"ocr={item['ocr_confidence']:.3f}: {item['text']}"
                )
        if row["failures"]:
            print(f"[{row['id']}] issues: {'; '.join(row['failures'])}")

    if args.json_out:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(
            json.dumps(
                {
                    "spec": str(args.spec),
                    "detector_variant": model_filename,
                    "allow_relaxed": settings.ENABLE_RELAXED_PANEL_SPLIT,
                    "strict_gutter_ratio": settings.PANEL_GUTTER_RATIO,
                    "results": results,
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )

    passed = sum(1 for r in results if r["status"] == "PASS")
    print(f"\nSummary: {passed}/{len(results)} passed.")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())

