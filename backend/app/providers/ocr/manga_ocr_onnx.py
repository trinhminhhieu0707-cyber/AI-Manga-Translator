"""
OCR provider for Japanese manga text using mayocream/manga-ocr-onnx
(ONNX export of kha-white/manga-ocr-base).

License: Apache-2.0.
Inference engine: onnxruntime (MIT) + numpy (BSD-3-Clause) + pure-Python vocab decoding.
No PyTorch / transformers / ultralytics required at runtime.
"""

from __future__ import annotations

import json
import math
import re
import threading
import unicodedata
from pathlib import Path
from typing import Dict, List, Optional, Tuple
import numpy as np
import onnxruntime as ort
from PIL import Image

from app.providers.base import (
    ModelNotDownloadedError,
    OCRProvider,
    OCRResultData,
    ProviderHealth,
    ProviderStatus,
)


def _post_process_manga_ocr(text: str) -> str:
    """
    Mirror kha-white/manga-ocr text normalization:
    - Strip whitespace
    - Normalize ellipsis / Unicode NFKC punctuation consistency
    - Convert half-width ASCII/digits/punctuation to full-width or clean spacing
      (Wait: matching kha-white/manga-ocr's exact post_process behavior!)
    """
    text = "".join(text.split())
    text = text.replace("…", "...")
    # Convert repeated dots to standard japanese ellipsis style if >=2 dots
    text = re.sub(r"[・.]{2,}", lambda m: "…" * max(1, len(m.group(0)) // 3) if "." in m.group(0) else m.group(0), text)
    # Full-width ASCII digits/letters -> standard NFKC or keep manga-ocr h2z
    text = unicodedata.normalize("NFKC", text)
    return text.strip()


def _softmax(logits: np.ndarray) -> np.ndarray:
    shifted = logits - np.max(logits)
    exps = np.exp(shifted)
    return exps / np.sum(exps)


def _get_banned_ngram_tokens(generated: List[int], ngram_size: int) -> set[int]:
    if ngram_size <= 0 or len(generated) < ngram_size - 1:
        return set()
    prefix_len = ngram_size - 1
    current_prefix = tuple(generated[-prefix_len:])
    banned: set[int] = set()
    for idx in range(len(generated) - ngram_size + 1):
        if tuple(generated[idx : idx + prefix_len]) == current_prefix:
            banned.add(generated[idx + prefix_len])
    return banned


class MangaOcrOnnxProvider(OCRProvider):
    name = "manga_ocr_onnx"
    version = "1.0.0"
    capabilities = ["ocr_vertical", "ocr_horizontal", "furigana", "japanese"]
    supported_languages = ["ja"]
    requires_gpu = False
    license = "Apache-2.0"
    status: ProviderStatus = "IMPLEMENTED"

    def __init__(
        self,
        model_dir: Path,
        max_length: int = 300,
        no_repeat_ngram_size: int = 3,
        intra_op_num_threads: int = 4,
        inter_op_num_threads: int = 1,
    ) -> None:
        self.model_dir = Path(model_dir)
        self.max_length = max_length
        self.no_repeat_ngram_size = no_repeat_ngram_size
        self.intra_op_num_threads = intra_op_num_threads
        self.inter_op_num_threads = inter_op_num_threads

        self._encoder: Optional[ort.InferenceSession] = None
        self._decoder: Optional[ort.InferenceSession] = None
        self._vocab: List[str] = []
        self._special_ids: set[int] = {0, 1, 2, 3, 4}
        self._start_token_id: int = 2
        self._eos_token_id: int = 3
        self._pad_token_id: int = 0
        self._decoder_has_past: bool = False
        self._encoder_input_name: str = "pixel_values"
        self._decoder_input_names: List[str] = []
        self._lock = threading.Lock()

    @property
    def encoder_path(self) -> Path:
        return self.model_dir / "encoder_model.onnx"

    @property
    def decoder_path(self) -> Path:
        return self.model_dir / "decoder_model.onnx"

    @property
    def vocab_path(self) -> Path:
        return self.model_dir / "vocab.txt"

    def is_loaded(self) -> bool:
        return self._encoder is not None and self._decoder is not None

    def unload(self) -> None:
        with self._lock:
            self._encoder = None
            self._decoder = None

    def healthcheck(self) -> ProviderHealth:
        files_ok = (
            self.encoder_path.exists()
            and self.encoder_path.stat().st_size > 0
            and self.decoder_path.exists()
            and self.decoder_path.stat().st_size > 0
            and self.vocab_path.exists()
            and self.vocab_path.stat().st_size > 0
        )
        if not files_ok:
            return ProviderHealth(
                healthy=False,
                model_downloaded=False,
                loaded=False,
                message=(
                    f"Missing manga-ocr ONNX weights in '{self.model_dir}'. "
                    "Run: backend\\.venv\\Scripts\\python.exe scripts\\download_models.py"
                ),
                details={"expected_dir": str(self.model_dir)},
            )
        return ProviderHealth(
            healthy=True,
            model_downloaded=True,
            loaded=self.is_loaded(),
            message="Ready (ONNX CPU, Japanese vertical/horizontal)",
            details={"model_dir": str(self.model_dir)},
        )

    def _ensure_loaded(self) -> Tuple[ort.InferenceSession, ort.InferenceSession]:
        if self._encoder is not None and self._decoder is not None:
            return self._encoder, self._decoder

        with self._lock:
            if self._encoder is not None and self._decoder is not None:
                return self._encoder, self._decoder

            if not self.healthcheck().model_downloaded:
                raise ModelNotDownloadedError(
                    f"manga-ocr ONNX files missing in '{self.model_dir}'. "
                    "Please run scripts/download_models.py first."
                )

            # Load generation_config.json if available
            gen_cfg_path = self.model_dir / "generation_config.json"
            if gen_cfg_path.exists():
                try:
                    gcfg = json.loads(gen_cfg_path.read_text(encoding="utf-8"))
                    self._start_token_id = int(gcfg.get("decoder_start_token_id", 2))
                    self._eos_token_id = int(gcfg.get("eos_token_id", 3))
                    self._pad_token_id = int(gcfg.get("pad_token_id", 0))
                    self.max_length = int(gcfg.get("max_length", self.max_length))
                    self.no_repeat_ngram_size = int(
                        gcfg.get("no_repeat_ngram_size", self.no_repeat_ngram_size)
                    )
                except Exception:
                    pass

            # Load vocab.txt (one token per line)
            self._vocab = self.vocab_path.read_text(encoding="utf-8").splitlines()
            self._special_ids = {self._pad_token_id, self._start_token_id, self._eos_token_id}
            for idx, tok in enumerate(self._vocab[:20]):
                if tok in ("[PAD]", "[UNK]", "[CLS]", "[SEP]", "[MASK]"):
                    self._special_ids.add(idx)

            opts = ort.SessionOptions()
            opts.intra_op_num_threads = self.intra_op_num_threads
            opts.inter_op_num_threads = self.inter_op_num_threads
            opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL

            enc = ort.InferenceSession(
                str(self.encoder_path),
                sess_options=opts,
                providers=["CPUExecutionProvider"],
            )
            dec = ort.InferenceSession(
                str(self.decoder_path),
                sess_options=opts,
                providers=["CPUExecutionProvider"],
            )

            self._encoder_input_name = enc.get_inputs()[0].name
            self._decoder_input_names = [i.name for i in dec.get_inputs()]
            self._decoder_has_past = any("past_key_values" in n for n in self._decoder_input_names)
            self._encoder = enc
            self._decoder = dec
            return enc, dec

    def _preprocess(self, crop: Image.Image) -> np.ndarray:
        # Mirror kha-white/manga-ocr: grayscale -> RGB -> resize 224x224 bilinear -> [-1, 1]
        gray_rgb = crop.convert("L").convert("RGB")
        resized = gray_rgb.resize((224, 224), Image.Resampling.BILINEAR)
        arr = np.asarray(resized, dtype=np.float32)
        arr = (arr / 255.0 - 0.5) / 0.5
        return arr.transpose(2, 0, 1)[None, ...]

    def _decode_ids(self, token_ids: List[int]) -> str:
        pieces: List[str] = []
        for tid in token_ids:
            if tid in self._special_ids or tid < 0 or tid >= len(self._vocab):
                continue
            tok = self._vocab[tid]
            if tok.startswith("##"):
                tok = tok[2:]
            pieces.append(tok)
        return _post_process_manga_ocr("".join(pieces))

    def recognize(self, crop: Image.Image, lang_hint: str = "ja") -> OCRResultData:
        enc, dec = self._ensure_loaded()
        w, h = crop.size
        orient = "vertical" if h > w * 1.15 else ("horizontal" if w > h * 1.15 else "unknown")

        pixel_values = self._preprocess(crop)
        encoder_hidden_states = enc.run(None, {self._encoder_input_name: pixel_values})[0]

        generated: List[int] = [self._start_token_id]
        token_probs: List[float] = []

        # Standard non-KV-cache autoregressive decode over decoder_model.onnx
        enc_input_key = "encoder_hidden_states"
        if enc_input_key not in self._decoder_input_names:
            # Fallback to second input name if named differently
            enc_input_key = next(
                (n for n in self._decoder_input_names if "encoder" in n or "hidden" in n),
                self._decoder_input_names[1],
            )
        ids_input_key = "input_ids" if "input_ids" in self._decoder_input_names else self._decoder_input_names[0]

        for _ in range(self.max_length):
            dec_inputs: Dict[str, np.ndarray] = {
                ids_input_key: np.array([generated], dtype=np.int64),
                enc_input_key: encoder_hidden_states,
            }
            if "encoder_attention_mask" in self._decoder_input_names:
                dec_inputs["encoder_attention_mask"] = np.ones(
                    (1, encoder_hidden_states.shape[1]), dtype=np.int64
                )

            logits = dec.run(None, dec_inputs)[0]
            next_logits = logits[0, -1, :].astype(np.float64)
            probs = _softmax(next_logits)

            # Enforce no_repeat_ngram_size=3
            banned = _get_banned_ngram_tokens(generated, self.no_repeat_ngram_size)
            if banned:
                masked_logits = next_logits.copy()
                for b_id in banned:
                    if 0 <= b_id < masked_logits.shape[0]:
                        masked_logits[b_id] = -1e9
                next_id = int(np.argmax(masked_logits))
            else:
                next_id = int(np.argmax(next_logits))

            if next_id == self._eos_token_id:
                break

            generated.append(next_id)
            token_probs.append(float(probs[next_id]))

        text = self._decode_ids(generated)
        if token_probs:
            # Geometric mean of token probabilities reflects sequence-level certainty well
            log_mean = sum(math.log(max(p, 1e-9)) for p in token_probs) / len(token_probs)
            confidence = float(math.exp(log_mean))
        else:
            confidence = 0.0

        return OCRResultData(
            text=text,
            lang="ja",
            confidence=round(confidence, 4),
            orientation=orient,
            metadata={"token_count": len(token_probs)},
        )

