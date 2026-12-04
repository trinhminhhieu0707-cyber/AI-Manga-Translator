"""
Parameterizable RapidOCR (ONNX) OCR provider base + English implementation (`rapidocr_en`).

Uses `rapidocr-onnxruntime` (Apache-2.0) with PP-OCRv4 detection + PP-OCRv3 English
recognition ONNX weights downloaded via `scripts/download_models.py` (SHA-256 verified).
No weights are bundled in the repository.

BaseRapidOcrProvider is parameterized by language/model filenames so `zh` / `ko`
can be added later using the exact same mechanism.
"""

from __future__ import annotations

import re
import threading
from pathlib import Path
from typing import Any, List, Optional, Sequence, Tuple
import cv2
import numpy as np
from PIL import Image

from app.providers.base import (
    ModelNotDownloadedError,
    OCRProvider,
    OCRResultData,
    ProviderHealth,
    ProviderStatus,
)

_HYPHEN_END_RE = re.compile(r"([A-Za-z]{2,})-$")
_HYPHEN_START_RE = re.compile(r"^([A-Za-z]{2,})")
_ASCII_RUN_RE = re.compile(r"[A-Za-z]+")

_WORDSEGMENT_LOCK = threading.Lock()
_WORDSEGMENT_READY = False


def _segment_long_spaceless_tokens(text: str, min_len: int = 16) -> str:
    """
    Optional post-processing using `wordsegment` (Apache-2.0) to split abnormally
    long spaceless ASCII letter runs (e.g. merged ALL-CAPS words), preserving case.
    """
    global _WORDSEGMENT_READY
    import wordsegment

    with _WORDSEGMENT_LOCK:
        if not _WORDSEGMENT_READY:
            wordsegment.load()
            _WORDSEGMENT_READY = True

    def _replace(match: re.Match[str]) -> str:
        tok = match.group(0)
        if len(tok) < min_len:
            return tok
        parts = wordsegment.segment(tok.lower())
        if len(parts) <= 1:
            return tok
        joined = " ".join(parts)
        if tok.isupper():
            return joined.upper()
        if tok[0].isupper() and tok[1:].islower():
            return joined.capitalize()
        return joined

    return _ASCII_RUN_RE.sub(_replace, text)


def _sort_ocr_line_items(items: Sequence[Tuple[Any, str, float]]) -> List[Tuple[Any, str, float]]:
    """
    Sort RapidOCR line detections top-to-bottom, left-to-right within each row.
    Each item is (quad_box, text, confidence).
    """
    if len(items) <= 1:
        return list(items)

    enriched = []
    for box, text, score in items:
        xs = [float(pt[0]) for pt in box]
        ys = [float(pt[1]) for pt in box]
        x1, x2 = min(xs), max(xs)
        y1, y2 = min(ys), max(ys)
        yc = (y1 + y2) * 0.5
        h = max(1.0, y2 - y1)
        enriched.append((yc, h, x1, (box, text, score)))

    enriched.sort(key=lambda t: t[0])
    rows: List[List[Tuple[float, float, float, Tuple[Any, str, float]]]] = []
    for item in enriched:
        yc, h, _x1, _orig = item
        placed = False
        for row in rows:
            row_yc = sum(r[0] for r in row) / len(row)
            row_h = sum(r[1] for r in row) / len(row)
            if abs(yc - row_yc) <= 0.55 * max(h, row_h):
                row.append(item)
                placed = True
                break
        if not placed:
            rows.append([item])

    rows.sort(key=lambda r: sum(x[0] for x in r) / len(r))
    ordered: List[Tuple[Any, str, float]] = []
    for row in rows:
        row.sort(key=lambda x: x[2])
        ordered.extend(x[3] for x in row)
    return ordered


def join_english_lines(lines: Sequence[str], *, join_hyphenated_words: bool = False) -> str:
    """
    Join multi-line English bubble text cleanly with spaces.
    When join_hyphenated_words=True, merges `WORD-` + `NEXT` (note: compound words
    such as `WELL-KNOWN` split across lines may also be joined without a hyphen).
    """
    cleaned = [re.sub(r"\s+", " ", ln).strip() for ln in lines if ln and ln.strip()]
    if not cleaned:
        return ""

    out = cleaned[0]
    for nxt in cleaned[1:]:
        if (
            join_hyphenated_words
            and _HYPHEN_END_RE.search(out)
            and _HYPHEN_START_RE.match(nxt)
            and not out.endswith("--")
        ):
            out = out[:-1] + nxt
        else:
            out = f"{out} {nxt}"
    return re.sub(r"\s+", " ", out).strip()


def split_horizontal_text_lines(bgr: np.ndarray, min_line_height: int = 8) -> List[np.ndarray]:
    """
    Heuristic horizontal line splitter used by `rec_only_lines` mode when
    bypassing RapidOCR's text-line detector (`use_det=False`).
    """
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    _, binary = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    row_density = np.sum(binary > 0, axis=1)
    active = row_density >= max(2, int(bgr.shape[1] * 0.01))

    bands: List[Tuple[int, int]] = []
    start: Optional[int] = None
    for y, is_on in enumerate(active):
        if is_on and start is None:
            start = y
        elif not is_on and start is not None:
            if (y - start) >= min_line_height:
                bands.append((start, y))
            start = None
    if start is not None and (bgr.shape[0] - start) >= min_line_height:
        bands.append((start, bgr.shape[0]))

    if len(bands) <= 1:
        return [bgr]

    crops: List[np.ndarray] = []
    h, w = bgr.shape[:2]
    for y1, y2 in bands:
        py1 = max(0, y1 - 4)
        py2 = min(h, y2 + 4)
        crops.append(bgr[py1:py2, 0:w])
    return crops


class BaseRapidOcrProvider(OCRProvider):
    """
    Reusable RapidOCR ONNX base class parameterized by language and model paths.
    Supports `det_rec` (RapidOCR det+rec) and `rec_only_lines` (line-split + rec only).
    """

    requires_gpu = False
    license = "Apache-2.0"

    def __init__(
        self,
        *,
        model_dir: Path,
        det_filename: str = "PP-OCRv4/ch_PP-OCRv4_det_infer.onnx",
        rec_filename: str = "PP-OCRv3/en_PP-OCRv3_rec_infer.onnx",
        mode: str = "det_rec",
        invert_dark_bg_threshold: float = 115.0,
        upscale_min_height_px: int = 48,
        upscale_target_height_px: int = 80,
        crop_pad_px: int = 10,
        join_hyphenated_words: bool = False,
        split_long_spaceless_runs: bool = False,
        long_spaceless_min_len: int = 16,
        intra_op_num_threads: int = 4,
        inter_op_num_threads: int = 1,
    ) -> None:
        self.model_dir = Path(model_dir)
        self.det_filename = det_filename
        self.rec_filename = rec_filename
        self.mode = mode if mode in ("det_rec", "rec_only_lines") else "det_rec"
        self.invert_dark_bg_threshold = float(invert_dark_bg_threshold)
        self.upscale_min_height_px = int(upscale_min_height_px)
        self.upscale_target_height_px = int(upscale_target_height_px)
        self.crop_pad_px = int(crop_pad_px)
        self.join_hyphenated_words = bool(join_hyphenated_words)
        self.split_long_spaceless_runs = bool(split_long_spaceless_runs)
        self.long_spaceless_min_len = int(long_spaceless_min_len)
        self.intra_op_num_threads = int(intra_op_num_threads)
        self.inter_op_num_threads = int(inter_op_num_threads)

        self._engine: Optional[Any] = None
        self._lock = threading.Lock()

    @property
    def det_path(self) -> Path:
        return self.model_dir / self.det_filename

    @property
    def rec_path(self) -> Path:
        return self.model_dir / self.rec_filename

    def is_loaded(self) -> bool:
        return self._engine is not None

    def unload(self) -> None:
        with self._lock:
            self._engine = None

    def healthcheck(self) -> ProviderHealth:
        det_ok = self.det_path.exists() and self.det_path.stat().st_size > 0
        rec_ok = self.rec_path.exists() and self.rec_path.stat().st_size > 0
        downloaded = det_ok and rec_ok
        missing = []
        if not det_ok:
            missing.append(self.det_filename)
        if not rec_ok:
            missing.append(self.rec_filename)

        return ProviderHealth(
            healthy=downloaded,
            model_downloaded=downloaded,
            loaded=self.is_loaded(),
            message=(
                f"{self.name} ONNX models ready."
                if downloaded
                else f"Missing RapidOCR model file(s) in {self.model_dir}: {', '.join(missing)}. Run scripts/download_models.py."
            ),
            details={
                "model_dir": str(self.model_dir),
                "det_path": str(self.det_path),
                "rec_path": str(self.rec_path),
                "mode": self.mode,
            },
        )

    def _ensure_loaded(self) -> Any:
        if self._engine is not None:
            return self._engine

        with self._lock:
            if self._engine is not None:
                return self._engine

            health = self.healthcheck()
            if not health.model_downloaded:
                raise ModelNotDownloadedError(health.message)

            from rapidocr_onnxruntime import RapidOCR

            self._engine = RapidOCR(
                det_model_path=str(self.det_path),
                rec_model_path=str(self.rec_path),
                use_cls=False,
                intra_op_num_threads=self.intra_op_num_threads,
                inter_op_num_threads=self.inter_op_num_threads,
            )
            return self._engine

    def _preprocess_crop(self, crop: Image.Image) -> np.ndarray:
        rgb = np.array(crop.convert("RGB"))
        bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
        gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)

        h, w = gray.shape[:2]
        # 1. Detect dark background + light text (inverted bubble) via border vs bright foreground
        border_strip = np.concatenate(
            [
                gray[: max(1, min(3, h)), :].ravel(),
                gray[max(0, h - min(3, h)) :, :].ravel(),
                gray[:, : max(1, min(3, w))].ravel(),
                gray[:, max(0, w - min(3, w)) :].ravel(),
            ]
        )
        border_median = float(np.median(border_strip)) if border_strip.size else float(np.median(gray))
        p96 = float(np.percentile(gray, 96))
        if border_median < self.invert_dark_bg_threshold and p96 > (border_median + 35.0):
            bgr = 255 - bgr
            # Gentle contrast normalization on inverted bubble
            lab = cv2.cvtColor(bgr, cv2.COLOR_BGR2LAB)
            l_ch, a_ch, b_ch = cv2.split(lab)
            l_ch = cv2.createCLAHE(clipLimit=1.5, tileGridSize=(4, 4)).apply(l_ch)
            bgr = cv2.cvtColor(cv2.merge((l_ch, a_ch, b_ch)), cv2.COLOR_LAB2BGR)

        # 2. Upscale small crops so thin comic uppercase strokes remain crisp
        min_side = min(h, w)
        if min_side > 0 and min_side < self.upscale_min_height_px:
            scale = min(4.0, max(1.0, self.upscale_target_height_px / float(min_side)))
            new_w = max(1, int(round(w * scale)))
            new_h = max(1, int(round(h * scale)))
            bgr = cv2.resize(bgr, (new_w, new_h), interpolation=cv2.INTER_CUBIC)

        # 3. White border padding prevents edge character clipping by DB text detector
        if self.crop_pad_px > 0:
            bgr = cv2.copyMakeBorder(
                bgr,
                self.crop_pad_px,
                self.crop_pad_px,
                self.crop_pad_px,
                self.crop_pad_px,
                cv2.BORDER_CONSTANT,
                value=(255, 255, 255),
            )
        return bgr

    def _run_raw_inference(self, bgr: np.ndarray, *, mode: str) -> Tuple[List[str], List[float]]:
        engine = self._ensure_loaded()
        if mode == "rec_only_lines":
            line_crops = split_horizontal_text_lines(bgr)
            texts: List[str] = []
            confs: List[float] = []
            for line_img in line_crops:
                res, _elapse = engine(line_img, use_det=False, use_cls=False, use_rec=True)
                if not res:
                    continue
                for item in res:
                    if isinstance(item, (list, tuple)) and len(item) >= 2:
                        txt = str(item[0] or "").strip()
                        sc = float(item[1]) if len(item) >= 2 else 0.0
                        if txt:
                            texts.append(txt)
                            confs.append(sc)
            return texts, confs

        # Default: det_rec mode
        res, _elapse = engine(bgr, use_det=True, use_cls=False, use_rec=True)
        if not res:
            return [], []
        ordered = _sort_ocr_line_items([(item[0], str(item[1] or ""), float(item[2])) for item in res])
        texts = [t.strip() for _, t, _ in ordered if t and t.strip()]
        confs = [s for _, t, s in ordered if t and t.strip()]
        return texts, confs

    def recognize(
        self,
        crop: Image.Image,
        lang_hint: str = "en",
        *,
        mode_override: Optional[str] = None,
        join_hyphenated_override: Optional[bool] = None,
        split_spaceless_override: Optional[bool] = None,
    ) -> OCRResultData:
        eff_mode = mode_override or self.mode
        eff_hyphen = (
            self.join_hyphenated_words
            if join_hyphenated_override is None
            else bool(join_hyphenated_override)
        )
        eff_split = (
            self.split_long_spaceless_runs
            if split_spaceless_override is None
            else bool(split_spaceless_override)
        )

        bgr = self._preprocess_crop(crop)
        lines, confs = self._run_raw_inference(bgr, mode=eff_mode)
        joined = join_english_lines(lines, join_hyphenated_words=eff_hyphen)
        if eff_split and joined:
            joined = _segment_long_spaceless_tokens(joined, min_len=self.long_spaceless_min_len)

        avg_conf = sum(confs) / len(confs) if confs else 0.0
        avg_conf = max(0.0, min(1.0, float(avg_conf)))
        return OCRResultData(
            text=joined,
            lang=self.supported_languages[0] if self.supported_languages else lang_hint,
            confidence=avg_conf,
            orientation="horizontal",
            metadata={
                "mode": eff_mode,
                "line_count": len(lines),
                "join_hyphenated_words": eff_hyphen,
                "split_long_spaceless_runs": eff_split,
            },
        )


class RapidOcrEnProvider(BaseRapidOcrProvider):
    """English comic OCR provider backed by RapidOCR (PP-OCRv4 det + PP-OCRv3 en rec)."""

    name = "rapidocr_en"
    version = "1.0.0"
    capabilities = ["ocr_horizontal", "english"]
    supported_languages = ["en"]
    status: ProviderStatus = "IMPLEMENTED"

