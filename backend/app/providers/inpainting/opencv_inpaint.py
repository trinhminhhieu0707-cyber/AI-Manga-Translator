"""
Real CPU OpenCV Inpainting Provider (solid_fill + Telea + Navier-Stokes).

Zero extra weight downloads required; works immediately on Windows CPU via opencv-python-headless.
"""

from __future__ import annotations

from typing import Optional, Tuple
import numpy as np
from PIL import Image

from app.providers.base import InpaintProvider, ProviderHealth, ProviderStatus


class OpenCVInpaintProvider(InpaintProvider):
    name = "opencv_inpaint"
    version = "1.0.0"
    capabilities = ["solid_fill", "opencv_telea", "opencv_ns"]
    supported_languages = ["*"]
    requires_gpu = False
    license = "Apache-2.0 / BSD-3-Clause (opencv-python-headless)"
    status: ProviderStatus = "IMPLEMENTED"

    def is_loaded(self) -> bool:
        try:
            import cv2  # noqa: F401
            return True
        except Exception:
            return False

    def unload(self) -> None:
        return None

    def healthcheck(self) -> ProviderHealth:
        try:
            import cv2
            return ProviderHealth(
                healthy=True,
                model_downloaded=True,
                loaded=True,
                message=f"OpenCV {cv2.__version__} ready (solid_fill, opencv_telea, opencv_ns).",
                details={"opencv_version": str(cv2.__version__)},
            )
        except Exception as exc:
            return ProviderHealth(
                healthy=False,
                model_downloaded=False,
                loaded=False,
                message=f"OpenCV unavailable: {exc}",
            )

    def inpaint(
        self,
        image: Image.Image,
        mask: Image.Image,
        *,
        method: str = "opencv_telea",
        fill_color: Optional[Tuple[int, int, int]] = None,
    ) -> Image.Image:
        rgb = image.convert("RGB")
        mask_l = mask.convert("L")
        if mask_l.size != rgb.size:
            raise ValueError(
                f"Mask size {mask_l.size} must match image size {rgb.size}."
            )

        rgb_arr = np.asarray(rgb, dtype=np.uint8)
        mask_arr = (np.asarray(mask_l, dtype=np.uint8) > 0).astype(np.uint8) * 255
        if not np.any(mask_arr):
            return rgb.copy()

        selected = (method or "opencv_telea").lower()
        if selected == "solid_fill":
            out = rgb_arr.copy()
            if fill_color is None:
                bg_pixels = out[mask_arr == 0]
                if len(bg_pixels) > 0:
                    med = np.median(bg_pixels, axis=0)
                    color = tuple(int(round(v)) for v in med)
                else:
                    color = (255, 255, 255)
            else:
                color = tuple(max(0, min(255, int(c))) for c in fill_color)
            out[mask_arr > 0] = np.array(color, dtype=np.uint8)
            return Image.fromarray(out, mode="RGB")

        import cv2

        bgr_arr = cv2.cvtColor(rgb_arr, cv2.COLOR_RGB2BGR)
        flag = cv2.INPAINT_NS if selected == "opencv_ns" else cv2.INPAINT_TELEA
        inpainted_bgr = cv2.inpaint(bgr_arr, mask_arr, inpaintRadius=3, flags=flag)
        inpainted_rgb = cv2.cvtColor(inpainted_bgr, cv2.COLOR_BGR2RGB)
        return Image.fromarray(inpainted_rgb, mode="RGB")
