"""
Detection provider for ogkalu/comic-text-and-bubble-detector (RT-DETR-v2 ONNX).

License: Apache-2.0 (model weights & card).
Inference engine: onnxruntime (MIT). No ultralytics dependency.
"""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Dict, List, Optional
import numpy as np
import onnxruntime as ort
from PIL import Image

from app.engines.tiling import compute_iou
from app.providers.base import (
    DetectionProvider,
    ModelNotDownloadedError,
    ProviderHealth,
    ProviderStatus,
    Region,
)

DEFAULT_ID2LABEL: Dict[int, str] = {
    0: "bubble",
    1: "text_bubble",
    2: "text_free",
}


class OgkaluRTDetrOnnxProvider(DetectionProvider):
    name = "ogkalu_rtdetr_onnx"
    version = "1.0.0"
    capabilities = ["bubble", "text_bubble", "text_free", "vertical_text_region"]
    supported_languages = ["*"]
    requires_gpu = False
    license = "Apache-2.0"
    status: ProviderStatus = "IMPLEMENTED"

    def __init__(
        self,
        model_dir: Path,
        model_filename: str = "detector.onnx",
        conf_threshold: float = 0.35,
        input_size: int = 640,
        nms_iou_threshold: float = 0.55,
        intra_op_num_threads: int = 4,
        inter_op_num_threads: int = 1,
    ) -> None:
        self.model_dir = Path(model_dir)
        self.model_filename = model_filename
        self.conf_threshold = conf_threshold
        self.input_size = input_size
        self.nms_iou_threshold = nms_iou_threshold
        self.intra_op_num_threads = intra_op_num_threads
        self.inter_op_num_threads = inter_op_num_threads

        self._session: Optional[ort.InferenceSession] = None
        self._id2label: Dict[int, str] = dict(DEFAULT_ID2LABEL)
        self._fixed_hw: Optional[tuple[int, int]] = None
        self._lock = threading.Lock()

    @property
    def model_path(self) -> Path:
        return self.model_dir / self.model_filename

    @property
    def config_path(self) -> Path:
        return self.model_dir / "config.json"

    def is_loaded(self) -> bool:
        return self._session is not None

    def unload(self) -> None:
        with self._lock:
            self._session = None

    def healthcheck(self) -> ProviderHealth:
        exists = self.model_path.exists() and self.model_path.stat().st_size > 0
        if not exists:
            return ProviderHealth(
                healthy=False,
                model_downloaded=False,
                loaded=False,
                message=(
                    f"Missing detector weights at '{self.model_path}'. "
                    "Run: backend\\.venv\\Scripts\\python.exe scripts\\download_models.py"
                ),
                details={"expected_path": str(self.model_path)},
            )
        return ProviderHealth(
            healthy=True,
            model_downloaded=True,
            loaded=self.is_loaded(),
            message="Ready (ONNX CPU)",
            details={
                "model_path": str(self.model_path),
                "model_filename": self.model_filename,
                "input_size": self.input_size,
                "conf_threshold": self.conf_threshold,
            },
        )

    def _ensure_loaded(self) -> ort.InferenceSession:
        if self._session is not None:
            return self._session
        with self._lock:
            if self._session is not None:
                return self._session
            if not self.model_path.exists() or self.model_path.stat().st_size == 0:
                raise ModelNotDownloadedError(
                    f"Detection model weights not found at '{self.model_path}'. "
                    "Please run scripts/download_models.py first."
                )

            if self.config_path.exists():
                try:
                    cfg = json.loads(self.config_path.read_text(encoding="utf-8"))
                    raw_map = cfg.get("id2label")
                    if isinstance(raw_map, dict):
                        self._id2label = {int(k): str(v) for k, v in raw_map.items()}
                except Exception:
                    self._id2label = dict(DEFAULT_ID2LABEL)

            opts = ort.SessionOptions()
            opts.intra_op_num_threads = self.intra_op_num_threads
            opts.inter_op_num_threads = self.inter_op_num_threads
            opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL

            sess = ort.InferenceSession(
                str(self.model_path),
                sess_options=opts,
                providers=["CPUExecutionProvider"],
            )
            in_shape = sess.get_inputs()[0].shape
            if (
                len(in_shape) == 4
                and isinstance(in_shape[2], int)
                and isinstance(in_shape[3], int)
            ):
                self._fixed_hw = (in_shape[2], in_shape[3])
            else:
                self._fixed_hw = None

            self._session = sess
            return self._session

    def detect(self, image: Image.Image) -> List[Region]:
        sess = self._ensure_loaded()
        rgb = image if image.mode == "RGB" else image.convert("RGB")
        orig_w, orig_h = rgb.size

        target_h, target_w = self._fixed_hw if self._fixed_hw else (self.input_size, self.input_size)
        resized = rgb.resize((target_w, target_h), Image.Resampling.BILINEAR)
        # Per upstream preprocessor_config.json: do_rescale=true (1/255), do_normalize=false
        arr = (np.asarray(resized, dtype=np.float32) / 255.0).transpose(2, 0, 1)[None, ...]
        # Verified against ground truth: ONNX export expects [orig_w, orig_h]
        orig_sizes = np.array([[orig_w, orig_h]], dtype=np.int64)

        labels, boxes, scores = sess.run(
            None,
            {"images": arr, "orig_target_sizes": orig_sizes},
        )

        raw_regions: List[Region] = []
        for lbl_id, box, sc in zip(labels[0], boxes[0], scores[0]):
            score = float(sc)
            if score < self.conf_threshold:
                continue
            x1, y1, x2, y2 = [float(v) for v in box]
            x1 = max(0.0, min(float(orig_w), x1))
            y1 = max(0.0, min(float(orig_h), y1))
            x2 = max(0.0, min(float(orig_w), x2))
            y2 = max(0.0, min(float(orig_h), y2))
            if x2 - x1 < 4.0 or y2 - y1 < 4.0:
                continue
            region_type = self._id2label.get(int(lbl_id), "unknown")
            raw_regions.append(
                Region(
                    bbox=(x1, y1, x2, y2),
                    region_type=region_type,
                    score=score,
                    metadata={"class_id": int(lbl_id), "input_hw": [target_h, target_w]},
                )
            )

        # Class-wise NMS to eliminate rare duplicate query predictions
        return self._nms_per_class(raw_regions, self.nms_iou_threshold)

    @staticmethod
    def _nms_per_class(regions: List[Region], iou_threshold: float) -> List[Region]:
        if len(regions) <= 1:
            return regions
        by_cls: Dict[str, List[Region]] = {}
        for r in regions:
            by_cls.setdefault(r.region_type, []).append(r)

        kept: List[Region] = []
        for cls_items in by_cls.values():
            cls_items.sort(key=lambda r: r.score, reverse=True)
            cls_kept: List[Region] = []
            for cand in cls_items:
                if any(compute_iou(cand.bbox, prev.bbox) >= iou_threshold for prev in cls_kept):
                    continue
                cls_kept.append(cand)
            kept.extend(cls_kept)
        return kept

