r"""
Download and verify SHA-256 checksums for M2a ONNX models.

Usage (from backend/.venv):
    backend\.venv\Scripts\python.exe scripts\download_models.py
    backend\.venv\Scripts\python.exe scripts\download_models.py --detector-variant all
    backend\.venv\Scripts\python.exe scripts\download_models.py --include-eval-pytorch
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional

from huggingface_hub import hf_hub_download


REPO_ROOT = Path(__file__).resolve().parent.parent
MODELS_ROOT = REPO_ROOT / "models"


@dataclass(frozen=True)
class ModelFileSpec:
    repo_id: str
    filename: str
    target_subdir: str
    sha256: Optional[str]  # Expected SHA-256 for large binary weights; None for tiny JSON/vocab


DETECTOR_COMMON_FILES: List[ModelFileSpec] = [
    ModelFileSpec(
        repo_id="ogkalu/comic-text-and-bubble-detector",
        filename="config.json",
        target_subdir="detection/ogkalu-comic-text-and-bubble-detector",
        sha256=None,
    ),
    ModelFileSpec(
        repo_id="ogkalu/comic-text-and-bubble-detector",
        filename="preprocessor_config.json",
        target_subdir="detection/ogkalu-comic-text-and-bubble-detector",
        sha256=None,
    ),
    ModelFileSpec(
        repo_id="ogkalu/comic-text-and-bubble-detector",
        filename="README.md",
        target_subdir="detection/ogkalu-comic-text-and-bubble-detector",
        sha256=None,
    ),
]

DETECTOR_VARIANTS: Dict[str, ModelFileSpec] = {
    "fp32": ModelFileSpec(
        repo_id="ogkalu/comic-text-and-bubble-detector",
        filename="detector.onnx",
        target_subdir="detection/ogkalu-comic-text-and-bubble-detector",
        sha256="065744e91c0594ad8663aa8b870ce3fb27222942eded5a3cc388ce23421bd195",
    ),
    "int8": ModelFileSpec(
        repo_id="ogkalu/comic-text-and-bubble-detector",
        filename="detector_int8.onnx",
        target_subdir="detection/ogkalu-comic-text-and-bubble-detector",
        sha256="b5022ad46416b6fe4f88b0cc082cfd2ff5b1cfc624088c2f19879485493f5913",
    ),
    "v4_int8": ModelFileSpec(
        repo_id="ogkalu/comic-text-and-bubble-detector",
        filename="detector-v4-s_int8.onnx",
        target_subdir="detection/ogkalu-comic-text-and-bubble-detector",
        sha256="5fe9e4f576e49d4e7e8b0e029d6d3cdc252abd4694113e1cae120e62c931ea79",
    ),
}

MANGA_OCR_ONNX_FILES: List[ModelFileSpec] = [
    ModelFileSpec(
        repo_id="mayocream/manga-ocr-onnx",
        filename="encoder_model.onnx",
        target_subdir="ocr/mayocream-manga-ocr-onnx",
        sha256="15fa8155fe9bc1a7d25d9bb353debaa4def033d0174e907dbd2dd6d995def85f",
    ),
    ModelFileSpec(
        repo_id="mayocream/manga-ocr-onnx",
        filename="decoder_model.onnx",
        target_subdir="ocr/mayocream-manga-ocr-onnx",
        sha256="ef7765261e9d1cdc34d89356986c2bbc2a082897f753a89605ae80fdfa61f5e8",
    ),
    ModelFileSpec(
        repo_id="mayocream/manga-ocr-onnx",
        filename="vocab.txt",
        target_subdir="ocr/mayocream-manga-ocr-onnx",
        sha256=None,
    ),
    ModelFileSpec(
        repo_id="mayocream/manga-ocr-onnx",
        filename="config.json",
        target_subdir="ocr/mayocream-manga-ocr-onnx",
        sha256=None,
    ),
    ModelFileSpec(
        repo_id="mayocream/manga-ocr-onnx",
        filename="generation_config.json",
        target_subdir="ocr/mayocream-manga-ocr-onnx",
        sha256=None,
    ),
    ModelFileSpec(
        repo_id="mayocream/manga-ocr-onnx",
        filename="preprocessor_config.json",
        target_subdir="ocr/mayocream-manga-ocr-onnx",
        sha256=None,
    ),
    ModelFileSpec(
        repo_id="mayocream/manga-ocr-onnx",
        filename="special_tokens_map.json",
        target_subdir="ocr/mayocream-manga-ocr-onnx",
        sha256=None,
    ),
    ModelFileSpec(
        repo_id="mayocream/manga-ocr-onnx",
        filename="tokenizer_config.json",
        target_subdir="ocr/mayocream-manga-ocr-onnx",
        sha256=None,
    ),
    ModelFileSpec(
        repo_id="mayocream/manga-ocr-onnx",
        filename="README.md",
        target_subdir="ocr/mayocream-manga-ocr-onnx",
        sha256=None,
    ),
]

RAPIDOCR_EN_FILES: List[ModelFileSpec] = [
    ModelFileSpec(
        repo_id="SWHL/RapidOCR",
        filename="PP-OCRv4/ch_PP-OCRv4_det_infer.onnx",
        target_subdir="ocr/rapidocr-en",
        sha256="d2a7720d45a54257208b1e13e36a8479894cb74155a5efe29462512d42f49da9",
    ),
    ModelFileSpec(
        repo_id="SWHL/RapidOCR",
        filename="PP-OCRv3/en_PP-OCRv3_rec_infer.onnx",
        target_subdir="ocr/rapidocr-en",
        sha256="ef7abd8bd3629ae57ea2c28b425c1bd258a871b93fd2fe7c433946ade9b5d9ea",
    ),
]

MANGA_OCR_PYTORCH_EVAL_FILES: List[ModelFileSpec] = [
    ModelFileSpec(
        repo_id="kha-white/manga-ocr-base",
        filename="pytorch_model.bin",
        target_subdir="ocr/kha-white-manga-ocr-base",
        sha256="c63e0bb5b3ff798c5991de18a8e0956c7ee6d1563aca6729029815eda6f5c2eb",
    ),
    ModelFileSpec(
        repo_id="kha-white/manga-ocr-base",
        filename="config.json",
        target_subdir="ocr/kha-white-manga-ocr-base",
        sha256=None,
    ),
    ModelFileSpec(
        repo_id="kha-white/manga-ocr-base",
        filename="preprocessor_config.json",
        target_subdir="ocr/kha-white-manga-ocr-base",
        sha256=None,
    ),
    ModelFileSpec(
        repo_id="kha-white/manga-ocr-base",
        filename="special_tokens_map.json",
        target_subdir="ocr/kha-white-manga-ocr-base",
        sha256=None,
    ),
    ModelFileSpec(
        repo_id="kha-white/manga-ocr-base",
        filename="tokenizer_config.json",
        target_subdir="ocr/kha-white-manga-ocr-base",
        sha256=None,
    ),
    ModelFileSpec(
        repo_id="kha-white/manga-ocr-base",
        filename="vocab.txt",
        target_subdir="ocr/kha-white-manga-ocr-base",
        sha256=None,
    ),
]


def compute_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(1024 * 1024):
            h.update(chunk)
    return h.hexdigest()


def verify_file(path: Path, expected_sha256: Optional[str]) -> bool:
    if not path.exists() or path.stat().st_size == 0:
        return False
    if path.suffix.lower() == ".json":
        try:
            json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return False
    if expected_sha256:
        actual = compute_sha256(path)
        if actual.lower() != expected_sha256.lower():
            return False
    return True


def download_and_verify(spec: ModelFileSpec, models_root: Path = MODELS_ROOT) -> Path:
    target_dir = models_root / spec.target_subdir
    target_dir.mkdir(parents=True, exist_ok=True)
    target_path = target_dir / spec.filename

    if verify_file(target_path, spec.sha256):
        print(f"[OK] {spec.target_subdir}/{spec.filename} (verified)")
        return target_path

    if target_path.exists():
        print(f"[RE-DOWNLOAD] Checksum/format mismatch for {target_path}, removing...")
        target_path.unlink()

    print(f"[DOWNLOADING] {spec.repo_id}/{spec.filename} -> {target_path}")
    hf_hub_download(
        repo_id=spec.repo_id,
        filename=spec.filename,
        local_dir=str(target_dir),
    )

    if not verify_file(target_path, spec.sha256):
        actual = compute_sha256(target_path) if target_path.exists() else "missing"
        if target_path.exists():
            target_path.unlink()
        raise RuntimeError(
            f"SHA-256 verification failed for {spec.repo_id}/{spec.filename}! "
            f"Expected={spec.sha256}, Actual={actual}"
        )

    sha_msg = f"sha256={spec.sha256[:12]}..." if spec.sha256 else "json/text ok"
    print(f"[VERIFIED] {spec.target_subdir}/{spec.filename} ({sha_msg})")
    return target_path


def main() -> int:
    parser = argparse.ArgumentParser(description="Download and verify AI Comic Translator M2a models.")
    parser.add_argument(
        "--detector-variant",
        choices=["fp32", "int8", "v4_int8", "all"],
        default="all",
        help="Detector ONNX variant(s) to download (default: all for benchmarking).",
    )
    parser.add_argument(
        "--skip-ocr",
        action="store_true",
        help="Skip downloading manga-ocr ONNX files.",
    )
    parser.add_argument(
        "--include-eval-pytorch",
        action="store_true",
        help="Also download PyTorch kha-white/manga-ocr-base for ONNX vs PyTorch comparison.",
    )
    parser.add_argument(
        "--models-root",
        type=Path,
        default=MODELS_ROOT,
        help="Destination root directory for model weights.",
    )
    args = parser.parse_args()

    specs: List[ModelFileSpec] = list(DETECTOR_COMMON_FILES)
    if args.detector_variant == "all":
        specs.extend(DETECTOR_VARIANTS.values())
    else:
        specs.append(DETECTOR_VARIANTS[args.detector_variant])

    if not args.skip_ocr:
        specs.extend(MANGA_OCR_ONNX_FILES)
        specs.extend(RAPIDOCR_EN_FILES)

    if args.include_eval_pytorch:
        specs.extend(MANGA_OCR_PYTORCH_EVAL_FILES)

    for spec in specs:
        download_and_verify(spec, models_root=args.models_root)

    print("\nAll requested models downloaded and SHA-256 verified successfully.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
