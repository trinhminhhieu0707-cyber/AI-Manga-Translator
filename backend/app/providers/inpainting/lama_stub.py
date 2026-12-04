"""
Explicit NOT_IMPLEMENTED slot for LaMa ONNX Inpainting (deferred beyond M3a).

Kept cleanly registered per Spec v3 Section 5.2 so UI/API report honest capability
status and return 409 Conflict if requested before post-M3a benchmark approval.
"""

from __future__ import annotations

from pathlib import Path
from typing import Optional, Tuple
from PIL import Image

from app.providers.base import (
    InpaintProvider,
    ProviderHealth,
    ProviderNotImplementedError,
    ProviderStatus,
)


class LamaOnnxStubProvider(InpaintProvider):
    name = "lama_onnx"
    version = "0.0.0-stub"
    capabilities = ["deep_inpaint_512", "complex_bg"]
    supported_languages = ["*"]
    requires_gpu = False
    license = "Apache-2.0 (planned: mayocream/lama-manga-onnx or Carve/LaMa-ONNX; user dataset check required)"
    status: ProviderStatus = "NOT_IMPLEMENTED"

    def __init__(self, model_dir: Optional[Path] = None) -> None:
        self.model_dir = model_dir

    def is_loaded(self) -> bool:
        return False

    def unload(self) -> None:
        return None

    def healthcheck(self) -> ProviderHealth:
        return ProviderHealth(
            healthy=False,
            model_downloaded=False,
            loaded=False,
            message=(
                "NOT_IMPLEMENTED: LaMa ONNX is not enabled in M3a. "
                "Use opencv_inpaint (solid_fill / opencv_telea / opencv_ns)."
            ),
            details={
                "planned_models": ["mayocream/lama-manga-onnx", "Carve/LaMa-ONNX"],
                "model_dir": str(self.model_dir) if self.model_dir else None,
            },
        )

    def inpaint(
        self,
        image: Image.Image,
        mask: Image.Image,
        *,
        method: str = "lama",
        fill_color: Optional[Tuple[int, int, int]] = None,
    ) -> Image.Image:
        raise ProviderNotImplementedError(
            "Inpaint provider 'lama_onnx' is NOT_IMPLEMENTED in M3a."
        )
