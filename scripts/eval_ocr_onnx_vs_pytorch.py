r"""
Evaluate mayocream/manga-ocr-onnx vs original PyTorch kha-white/manga-ocr-base
on >= 30 Japanese manga crops, plus calibrate LOW_CONFIDENCE_THRESHOLD on
deliberately degraded/hard crops where real OCR errors occur.

Usage:
    backend\.venv\Scripts\python.exe scripts\eval_ocr_onnx_vs_pytorch.py
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Tuple
from PIL import Image, ImageDraw, ImageFilter

REPO_ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = REPO_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.providers.ocr.manga_ocr_onnx import MangaOcrOnnxProvider, _post_process_manga_ocr


def _levenshtein(a: str, b: str) -> int:
    if a == b:
        return 0
    if not a:
        return len(b)
    if not b:
        return len(a)
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, start=1):
        curr = [i]
        for j, cb in enumerate(b, start=1):
            cost = 0 if ca == cb else 1
            curr.append(min(curr[-1] + 1, prev[j] + 1, prev[j - 1] + cost))
        prev = curr
    return prev[-1]


def cer(pred: str, ref: str) -> float:
    if not ref:
        return 0.0 if not pred else 1.0
    return _levenshtein(pred, ref) / len(ref)


def _load_pytorch_reference(pytorch_dir: Path):
    import torch
    from transformers import AutoTokenizer, ViTImageProcessor, VisionEncoderDecoderModel

    processor = ViTImageProcessor.from_pretrained(str(pytorch_dir))
    tokenizer = AutoTokenizer.from_pretrained(str(pytorch_dir))
    model = VisionEncoderDecoderModel.from_pretrained(str(pytorch_dir))
    model.eval()
    return processor, tokenizer, model, torch


def _run_pytorch_ocr(crop: Image.Image, processor, tokenizer, model, torch) -> str:
    img = crop.convert("L").convert("RGB")
    pixel_values = processor(images=img, return_tensors="pt").pixel_values
    with torch.no_grad():
        out_ids = model.generate(pixel_values, max_length=300, num_beams=1)
    raw = tokenizer.decode(out_ids[0], skip_special_tokens=True)
    return _post_process_manga_ocr(raw)


def _generate_challenging_crops(font_path: Path) -> List[Tuple[str, Image.Image, str]]:
    """Create deliberately degraded/hard crops to observe real OCR errors and calibrate confidence."""
    from PIL import ImageFont

    font_small = ImageFont.truetype(str(font_path), size=13)
    font_med = ImageFont.truetype(str(font_path), size=28)
    samples: List[Tuple[str, Image.Image, str]] = []

    # 1. Very blurry vertical text
    im1 = Image.new("RGB", (90, 220), (245, 245, 245))
    d1 = ImageDraw.Draw(im1)
    for idx, ch in enumerate("ドカーン！！"):
        d1.text((45, 16 + idx * 32), ch, font=font_med, fill=(20, 20, 20), anchor="mt")
    im1 = im1.filter(ImageFilter.GaussianBlur(radius=2.8))
    samples.append(("blur_heavy", im1, "ドカーン!!"))

    # 2. Low-contrast tiny text
    im2 = Image.new("RGB", (80, 140), (195, 195, 195))
    d2 = ImageDraw.Draw(im2)
    for idx, ch in enumerate("ひそひそ"):
        d2.text((40, 20 + idx * 20), ch, font=font_small, fill=(145, 145, 145), anchor="mt")
    samples.append(("low_contrast_tiny", im2, "ひそひそ"))

    # 3. Rotated stylized SFX-like crop (35 deg)
    im3 = Image.new("RGB", (180, 180), (255, 255, 255))
    d3 = ImageDraw.Draw(im3)
    d3.text((90, 90), "ゴゴゴ", font=font_med, fill=(10, 10, 10), anchor="mm")
    im3 = im3.rotate(38, fillcolor=(255, 255, 255))
    samples.append(("rotated_sfx", im3, "ゴゴゴ"))

    # 4. Heavily clipped / noisy crop
    im4 = Image.new("RGB", (70, 120), (240, 240, 240))
    d4 = ImageDraw.Draw(im4)
    d4.text((10, 10), "破壊光線", font=font_med, fill=(20, 20, 20))
    samples.append(("clipped_partial", im4.crop((0, 0, 48, 36)), "破壊光線"))

    # 5. Pure blank / halftone noise (non-text false positive simulation)
    im5 = Image.new("RGB", (100, 100), (235, 235, 235))
    d5 = ImageDraw.Draw(im5)
    for x in range(0, 100, 8):
        for y in range(0, 100, 8):
            d5.ellipse([x, y, x + 2, y + 2], fill=(120, 120, 120))
    samples.append(("halftone_non_text", im5, ""))

    return samples


def main() -> int:
    fixtures_dir = REPO_ROOT / "backend" / "tests" / "fixtures" / "synthetic_manga"
    manifest_path = fixtures_dir / "manifest.json"
    if not manifest_path.exists():
        raise FileNotFoundError("Run scripts/generate_test_samples.py first.")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    crops = manifest["crops"]
    assert len(crops) >= 30, f"Expected >= 30 crops, found {len(crops)}"

    onnx_dir = REPO_ROOT / "models" / "ocr" / "mayocream-manga-ocr-onnx"
    pytorch_dir = REPO_ROOT / "models" / "ocr" / "kha-white-manga-ocr-base"

    onnx_provider = MangaOcrOnnxProvider(model_dir=onnx_dir)
    if not onnx_provider.healthcheck().model_downloaded:
        raise RuntimeError("Missing ONNX OCR weights. Run scripts/download_models.py.")
    if not (pytorch_dir / "pytorch_model.bin").exists():
        raise RuntimeError(
            "Missing PyTorch reference weights. Run scripts/download_models.py --include-eval-pytorch"
        )

    # Warm load
    t0 = time.perf_counter()
    onnx_provider._ensure_loaded()
    onnx_load_s = time.perf_counter() - t0

    t1 = time.perf_counter()
    processor, tokenizer, pt_model, torch = _load_pytorch_reference(pytorch_dir)
    pt_load_s = time.perf_counter() - t1

    results: List[Dict[str, Any]] = []
    onnx_times: List[float] = []
    pt_times: List[float] = []

    for idx, item in enumerate(crops):
        img_path = fixtures_dir / item["image_path"]
        with Image.open(img_path) as im:
            rgb = im.convert("RGB")

            ts = time.perf_counter()
            onnx_res = onnx_provider.recognize(rgb, lang_hint="ja")
            dt_onnx = time.perf_counter() - ts

            ts2 = time.perf_counter()
            pt_text = _run_pytorch_ocr(rgb, processor, tokenizer, pt_model, torch)
            dt_pt = time.perf_counter() - ts2

        if idx > 0:  # exclude cold warmup run
            onnx_times.append(dt_onnx)
            pt_times.append(dt_pt)

        gt_norm = _post_process_manga_ocr(item["expected_text"])
        diff_cer = cer(onnx_res.text, pt_text)
        gt_cer_onnx = cer(onnx_res.text, gt_norm)
        gt_cer_pt = cer(pt_text, gt_norm)

        results.append(
            {
                "id": item["id"],
                "gt": gt_norm,
                "onnx": onnx_res.text,
                "pytorch": pt_text,
                "onnx_conf": onnx_res.confidence,
                "onnx_vs_pt_exact": onnx_res.text == pt_text,
                "onnx_vs_pt_cer": diff_cer,
                "onnx_gt_exact": onnx_res.text == gt_norm,
                "pt_gt_exact": pt_text == gt_norm,
                "onnx_gt_cer": gt_cer_onnx,
                "pt_gt_cer": gt_cer_pt,
            }
        )

    n = len(results)
    exact_agree = sum(1 for r in results if r["onnx_vs_pt_exact"])
    mean_agree_cer = sum(r["onnx_vs_pt_cer"] for r in results) / n
    onnx_gt_acc = sum(1 for r in results if r["onnx_gt_exact"]) / n
    pt_gt_acc = sum(1 for r in results if r["pt_gt_exact"]) / n
    clean_confs = [r["onnx_conf"] for r in results if r["onnx_gt_exact"]]
    clean_err_confs = [r["onnx_conf"] for r in results if not r["onnx_gt_exact"]]

    print(f"=== ONNX vs PyTorch Evaluation ({n} Japanese crops) ===")
    print(f"ONNX load time: {onnx_load_s:.2f}s | Mean warm crop time (from #2): {sum(onnx_times)/len(onnx_times)*1000:.1f} ms")
    print(f"PyTorch load time: {pt_load_s:.2f}s | Mean warm crop time (from #2): {sum(pt_times)/len(pt_times)*1000:.1f} ms")
    print(f"ONNX vs PyTorch exact agreement: {exact_agree}/{n} ({exact_agree/n*100:.1f}%)")
    print(f"ONNX vs PyTorch mean CER       : {mean_agree_cer*100:.2f}%")
    print(f"ONNX exact accuracy vs GT      : {onnx_gt_acc*100:.1f}% | PyTorch exact accuracy vs GT: {pt_gt_acc*100:.1f}%")
    if clean_confs:
        print(f"Clean exact-match confidence   : min={min(clean_confs):.4f}, mean={sum(clean_confs)/len(clean_confs):.4f}")
    if clean_err_confs:
        print(f"Clean mismatch confidence      : min={min(clean_err_confs):.4f}, max={max(clean_err_confs):.4f}")
    for r in results:
        if not r["onnx_vs_pt_exact"] or not r["onnx_gt_exact"]:
            print(f"  [DIFF {r['id']}] gt='{r['gt']}' | onnx='{r['onnx']}' (conf={r['onnx_conf']:.3f}) | pt='{r['pytorch']}'")

    print("\n=== Hard/Degraded Crops for LOW_CONFIDENCE_THRESHOLD Calibration ===")
    hard_samples = _generate_challenging_crops(REPO_ROOT / "assets" / "fonts" / "NotoSansJP.ttf")
    hard_err_confs: List[float] = []
    for name, img, expected in hard_samples:
        res = onnx_provider.recognize(img, lang_hint="ja")
        c = cer(res.text, _post_process_manga_ocr(expected)) if expected else (0.0 if not res.text else 1.0)
        is_err = c > 0.0
        if is_err:
            hard_err_confs.append(res.confidence)
        print(f"  [{name}] expected='{expected}' | pred='{res.text}' | conf={res.confidence:.4f} | CER={c:.2f}")

    if clean_confs and hard_err_confs:
        print(
            f"\nCalibration summary -> Clean exact min={min(clean_confs):.4f}; "
            f"Hard/misread confs={[round(x, 4) for x in hard_err_confs]}"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
