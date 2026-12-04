"""
Evaluation & A/B benchmark script for English OCR (`rapidocr_en`) vs `manga_ocr_onnx`.

Usage:
  1. Generate label template from local real pages (no manual bbox typing):
       .\\backend\\.venv\\Scripts\\python.exe .\\scripts\\eval_ocr_en.py --init

  2. Fill in `"expected_text"` in `test_samples/real/eval_labels.json`, then run:
       .\\backend\\.venv\\Scripts\\python.exe .\\scripts\\eval_ocr_en.py

  3. Run synthetic Pillow A/B benchmark (det_rec vs rec_only_lines, hyphenation on/off):
       .\\backend\\.venv\\Scripts\\python.exe .\\scripts\\eval_ocr_en.py --synthetic-ab
"""

from __future__ import annotations

import argparse
import json
import os
import re
import statistics
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from PIL import Image, ImageDraw, ImageFont

ROOT_DIR = Path(__file__).resolve().parent.parent
BACKEND_DIR = ROOT_DIR / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

os.chdir(BACKEND_DIR)

from app.config import get_settings  # noqa: E402
from app.engines.bubble_grouping import group_detector_regions  # noqa: E402
from app.providers.detection.rtdetr_onnx import OgkaluRTDetrOnnxProvider  # noqa: E402
from app.providers.ocr.manga_ocr_onnx import MangaOcrOnnxProvider  # noqa: E402
from app.providers.ocr.rapidocr_provider import RapidOcrEnProvider  # noqa: E402

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}


def _levenshtein(seq_a: Any, seq_b: Any) -> int:
    la, lb = len(seq_a), len(seq_b)
    if la == 0:
        return lb
    if lb == 0:
        return la
    prev = list(range(lb + 1))
    for i, ca in enumerate(seq_a, start=1):
        curr = [i]
        for j, cb in enumerate(seq_b, start=1):
            cost = 0 if ca == cb else 1
            curr.append(min(curr[-1] + 1, prev[j] + 1, prev[j - 1] + cost))
        prev = curr
    return prev[-1]


def _norm_words(text: str) -> List[str]:
    return re.sub(r"\s+", " ", (text or "").strip()).lower().split()


def _norm_chars(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip()).lower()


def _spaceless(text: str) -> str:
    return re.sub(r"\s+", "", (text or "")).lower()


def _is_space_only_error(pred: str, expected: str) -> bool:
    p_norm = _norm_chars(pred)
    e_norm = _norm_chars(expected)
    if p_norm == e_norm:
        return False
    return _spaceless(pred) == _spaceless(expected)


def _summarize_conf(values: List[float]) -> str:
    if not values:
        return "n=0"
    sv = sorted(values)
    p50 = statistics.median(sv)
    mean = statistics.mean(sv)
    return f"n={len(sv)}, min={sv[0]:.3f}, median={p50:.3f}, mean={mean:.3f}, max={sv[-1]:.3f}"


def _crop_bubble(image: Image.Image, bbox: List[float]) -> Image.Image:
    x1, y1, x2, y2 = [int(round(v)) for v in bbox[:4]]
    x1 = max(0, min(image.width - 1, x1))
    y1 = max(0, min(image.height - 1, y1))
    x2 = max(x1 + 1, min(image.width, x2))
    y2 = max(y1 + 1, min(image.height, y2))
    return image.crop((x1, y1, x2, y2))


def _list_images(input_dir: Path) -> List[Path]:
    if not input_dir.exists():
        return []
    return sorted(
        p for p in input_dir.iterdir()
        if p.is_file() and p.suffix.lower() in IMAGE_EXTS
    )


def init_labels_template(input_dir: Path, labels_path: Path) -> int:
    settings = get_settings()
    images = _list_images(input_dir)
    if not images:
        print(f"No images found in {input_dir}. Place local test pages there first.")
        return 1

    detector = OgkaluRTDetrOnnxProvider(
        model_dir=settings.MODELS_ROOT / "detection" / "ogkalu-comic-text-and-bubble-detector",
        model_filename=settings.resolved_detection_model_filename(),
        conf_threshold=settings.DETECTION_CONFIDENCE_THRESHOLD,
        input_size=settings.DETECTION_INPUT_SIZE,
        intra_op_num_threads=settings.ORT_INTRA_OP_THREADS,
        inter_op_num_threads=settings.ORT_INTER_OP_THREADS,
    )

    pages_out: Dict[str, Any] = {}
    total_bubbles = 0
    for img_path in images:
        with Image.open(img_path) as im:
            rgb = im.convert("RGB")
            dets = detector.detect(rgb)
            grouped = group_detector_regions(dets, default_lang="en")
        bubbles = []
        for idx, g in enumerate(grouped, start=1):
            bubbles.append(
                {
                    "id": f"{img_path.stem}_b{idx:03d}",
                    "reading_order": idx,
                    "bubble_type": g.bubble_type,
                    "source_class": g.source_class,
                    "bbox": [round(float(v), 1) for v in g.bbox],
                    "expected_text": "",
                }
            )
        pages_out[img_path.name] = {"bubbles": bubbles}
        total_bubbles += len(bubbles)
        print(f"[init] {img_path.name}: {len(bubbles)} bubbles detected")

    labels_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "_note": "Fill expected_text for bubbles you want to evaluate; leave empty string to skip.",
        "pages": pages_out,
    }
    labels_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Wrote template with {total_bubbles} bubbles to {labels_path}")
    return 0


def _eval_samples(
    samples: List[Tuple[str, Image.Image, str]],
    label: str,
    recognize_fn: Any,
) -> Dict[str, Any]:
    total = len(samples)
    exact_matches = 0
    space_only_errors = 0
    total_word_edits = 0
    total_ref_words = 0
    total_char_edits = 0
    total_ref_chars = 0
    latencies_ms: List[float] = []
    conf_correct: List[float] = []
    conf_wrong: List[float] = []
    per_item: List[Dict[str, Any]] = []

    for item_id, crop, expected in samples:
        t0 = time.perf_counter()
        res = recognize_fn(crop)
        dt_ms = (time.perf_counter() - t0) * 1000.0
        latencies_ms.append(dt_ms)

        pred = (res.text or "").strip()
        conf = float(res.confidence or 0.0)

        p_norm = _norm_chars(pred)
        e_norm = _norm_chars(expected)
        is_exact = p_norm == e_norm
        is_space_only = _is_space_only_error(pred, expected)

        if is_exact:
            exact_matches += 1
            conf_correct.append(conf)
        else:
            conf_wrong.append(conf)
        if is_space_only:
            space_only_errors += 1

        pw = _norm_words(pred)
        ew = _norm_words(expected)
        total_word_edits += _levenshtein(pw, ew)
        total_ref_words += max(1, len(ew))

        total_char_edits += _levenshtein(p_norm, e_norm)
        total_ref_chars += max(1, len(e_norm))

        per_item.append(
            {
                "id": item_id,
                "expected": expected,
                "predicted": pred,
                "confidence": round(conf, 4),
                "ms": round(dt_ms, 1),
                "exact": is_exact,
                "space_only_error": is_space_only,
            }
        )

    word_acc = max(0.0, 1.0 - (total_word_edits / max(1, total_ref_words)))
    cer = total_char_edits / max(1, total_ref_chars)
    avg_ms = statistics.mean(latencies_ms) if latencies_ms else 0.0
    total_ms = sum(latencies_ms)

    print(f"\n=== {label} (n={total}) ===")
    print(f"  Exact match     : {exact_matches}/{total} ({exact_matches / max(1, total):.1%})")
    print(f"  Word accuracy   : {word_acc:.1%} (WER={total_word_edits}/{total_ref_words})")
    print(f"  CER             : {cer:.1%} ({total_char_edits}/{total_ref_chars})")
    print(f"  Sai chi do dau cach: {space_only_errors}/{total} ({space_only_errors / max(1, total):.1%})")
    print(f"  Latency         : {avg_ms:.1f} ms/bubble (total {total_ms:.1f} ms)")
    print(f"  Conf (correct)  : {_summarize_conf(conf_correct)}")
    print(f"  Conf (wrong)    : {_summarize_conf(conf_wrong)}")

    return {
        "label": label,
        "total": total,
        "exact": exact_matches,
        "word_accuracy": word_acc,
        "cer": cer,
        "space_only_errors": space_only_errors,
        "avg_ms_per_bubble": avg_ms,
        "total_ms": total_ms,
        "items": per_item,
    }


def _build_synthetic_samples() -> List[Tuple[str, Image.Image, str]]:
    font_path = ROOT_DIR / "assets" / "fonts" / "NotoSansJP.ttf"
    font_lg = ImageFont.truetype(str(font_path), 24)
    font_sm = ImageFont.truetype(str(font_path), 11)

    def make_card(
        lines: List[str],
        *,
        bg: Tuple[int, int, int] = (255, 255, 255),
        fg: Tuple[int, int, int] = (15, 15, 15),
        font: ImageFont.FreeTypeFont = font_lg,
        width: int = 340,
        line_gap: int = 8,
        pad: int = 18,
    ) -> Image.Image:
        line_h = font.getbbox("Ag")[3] - font.getbbox("Ag")[1]
        height = pad * 2 + len(lines) * line_h + max(0, len(lines) - 1) * line_gap + 8
        im = Image.new("RGB", (width, height), bg)
        draw = ImageDraw.Draw(im)
        y = pad
        for ln in lines:
            draw.text((pad, y), ln, fill=fg, font=font)
            y += line_h + line_gap
        return im

    return [
        (
            "caps_multiline",
            make_card(["WAIT A SECOND!", "WHAT ARE YOU", "DOING HERE?!"]),
            "WAIT A SECOND! WHAT ARE YOU DOING HERE?!",
        ),
        (
            "dark_bg_light_text",
            make_card(["I WILL NEVER", "FORGIVE YOU!"], bg=(20, 20, 20), fg=(245, 245, 245)),
            "I WILL NEVER FORGIVE YOU!",
        ),
        (
            "small_crop",
            make_card(["THIS IS FINE."], font=font_sm, width=160, pad=6, line_gap=4),
            "THIS IS FINE.",
        ),
        (
            "mixed_dialogue",
            make_card(["Hey, did you", "hear the news", "about the tournament?"]),
            "Hey, did you hear the news about the tournament?",
        ),
        (
            "hyphen_split",
            make_card(["IT WAS AN IM-", "POSSIBLE MISSION!"]),
            "IT WAS AN IMPOSSIBLE MISSION!",
        ),
        (
            "hyphen_compound",
            make_card(["HE IS A WELL-", "KNOWN HERO."]),
            "HE IS A WELL-KNOWN HERO.",
        ),
    ]


def run_synthetic_ab() -> int:
    settings = get_settings()
    en_provider = RapidOcrEnProvider(
        model_dir=settings.MODELS_ROOT / "ocr" / "rapidocr-en",
        invert_dark_bg_threshold=settings.OCR_EN_INVERT_DARK_BG_THRESHOLD,
        upscale_min_height_px=settings.OCR_EN_UPSCALE_MIN_HEIGHT_PX,
        upscale_target_height_px=settings.OCR_EN_UPSCALE_TARGET_HEIGHT_PX,
        crop_pad_px=settings.OCR_EN_CROP_PAD_PX,
        intra_op_num_threads=settings.ORT_INTRA_OP_THREADS,
        inter_op_num_threads=settings.ORT_INTER_OP_THREADS,
    )
    ja_baseline = MangaOcrOnnxProvider(
        model_dir=settings.MODELS_ROOT / "ocr" / "mayocream-manga-ocr-onnx",
        intra_op_num_threads=settings.ORT_INTRA_OP_THREADS,
        inter_op_num_threads=settings.ORT_INTER_OP_THREADS,
    )

    samples = _build_synthetic_samples()
    # Warm up ONNX sessions once
    _ = en_provider.recognize(samples[0][1], mode_override="det_rec")
    _ = en_provider.recognize(samples[0][1], mode_override="rec_only_lines")
    _ = ja_baseline.recognize(samples[0][1])

    _eval_samples(
        samples,
        "rapidocr_en [det_rec, hyphen=False]",
        lambda im: en_provider.recognize(im, mode_override="det_rec", join_hyphenated_override=False),
    )
    _eval_samples(
        samples,
        "rapidocr_en [det_rec, hyphen=True]",
        lambda im: en_provider.recognize(im, mode_override="det_rec", join_hyphenated_override=True),
    )
    _eval_samples(
        samples,
        "rapidocr_en [rec_only_lines, hyphen=False]",
        lambda im: en_provider.recognize(im, mode_override="rec_only_lines", join_hyphenated_override=False),
    )
    _eval_samples(
        samples,
        "manga_ocr_onnx [baseline on EN]",
        lambda im: ja_baseline.recognize(im, lang_hint="en"),
    )
    return 0


def run_eval_on_labels(input_dir: Path, labels_path: Path) -> int:
    if not labels_path.exists():
        print(f"Labels file not found: {labels_path}")
        print("Run with --init first to auto-generate a template from detected bubbles.")
        return 1

    data = json.loads(labels_path.read_text(encoding="utf-8"))
    pages = data.get("pages", {})
    samples: List[Tuple[str, Image.Image, str]] = []
    page_count = 0

    for page_name, page_info in pages.items():
        img_path = input_dir / page_name
        if not img_path.exists():
            continue
        bubbles = page_info.get("bubbles", [])
        labeled_in_page = [b for b in bubbles if (b.get("expected_text") or "").strip()]
        if not labeled_in_page:
            continue
        page_count += 1
        with Image.open(img_path) as im:
            rgb = im.convert("RGB")
            for b in labeled_in_page:
                crop = _crop_bubble(rgb, b["bbox"])
                samples.append((b["id"], crop, b["expected_text"].strip()))

    if not samples:
        print(f"No labeled bubbles with non-empty expected_text found in {labels_path}.")
        return 1

    settings = get_settings()
    en_provider = RapidOcrEnProvider(
        model_dir=settings.MODELS_ROOT / "ocr" / "rapidocr-en",
        invert_dark_bg_threshold=settings.OCR_EN_INVERT_DARK_BG_THRESHOLD,
        upscale_min_height_px=settings.OCR_EN_UPSCALE_MIN_HEIGHT_PX,
        upscale_target_height_px=settings.OCR_EN_UPSCALE_TARGET_HEIGHT_PX,
        crop_pad_px=settings.OCR_EN_CROP_PAD_PX,
        intra_op_num_threads=settings.ORT_INTRA_OP_THREADS,
        inter_op_num_threads=settings.ORT_INTER_OP_THREADS,
    )
    ja_baseline = MangaOcrOnnxProvider(
        model_dir=settings.MODELS_ROOT / "ocr" / "mayocream-manga-ocr-onnx",
        intra_op_num_threads=settings.ORT_INTRA_OP_THREADS,
        inter_op_num_threads=settings.ORT_INTER_OP_THREADS,
    )

    print(f"Evaluating {len(samples)} bubbles across {page_count} page(s)...")
    if len(samples) < 30:
        print(
            f"[NOTE] Sample count ({len(samples)}) < 30; treat threshold conclusions "
            "as provisional until >= 30 bubbles are labeled."
        )

    r_det = _eval_samples(
        samples,
        "rapidocr_en [det_rec]",
        lambda im: en_provider.recognize(im, mode_override="det_rec", join_hyphenated_override=False),
    )
    r_rec = _eval_samples(
        samples,
        "rapidocr_en [rec_only_lines]",
        lambda im: en_provider.recognize(im, mode_override="rec_only_lines", join_hyphenated_override=False),
    )
    r_ja = _eval_samples(
        samples,
        "manga_ocr_onnx [baseline on EN]",
        lambda im: ja_baseline.recognize(im, lang_hint="en"),
    )

    print(
        f"\nPer-page average ({page_count} pages): "
        f"det_rec={r_det['total_ms'] / page_count:.1f} ms/page, "
        f"rec_only_lines={r_rec['total_ms'] / page_count:.1f} ms/page, "
        f"manga_ocr={r_ja['total_ms'] / page_count:.1f} ms/page"
    )
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Evaluate English OCR (rapidocr_en vs manga_ocr_onnx).")
    parser.add_argument(
        "--input-dir",
        type=Path,
        default=ROOT_DIR / "test_samples" / "real",
        help="Directory containing local real test comic pages (gitignored).",
    )
    parser.add_argument(
        "--labels",
        type=Path,
        default=None,
        help="Path to ground-truth labels JSON (default: <input-dir>/eval_labels.json).",
    )
    parser.add_argument(
        "--init",
        action="store_true",
        help="Run detector+grouping to generate template labels JSON with empty expected_text.",
    )
    parser.add_argument(
        "--synthetic-ab",
        action="store_true",
        help="Run synthetic Pillow A/B comparison (det_rec vs rec_only_lines, hyphenation on/off).",
    )
    args = parser.parse_args()

    if args.synthetic_ab:
        return run_synthetic_ab()

    labels_path = args.labels or (args.input_dir / "eval_labels.json")
    if args.init:
        return init_labels_template(args.input_dir, labels_path)
    return run_eval_on_labels(args.input_dir, labels_path)


if __name__ == "__main__":
    raise SystemExit(main())
