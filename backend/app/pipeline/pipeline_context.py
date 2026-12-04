"""Shared execution context passed across pipeline stages for a single page."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional
from PIL import Image

from app.engines.tiling import TileWindow
from app.engines.bubble_grouping import LogicalBubble
from app.engines.panel_split import PanelRegion


def sha256_json(payload: Any) -> str:
    serialized = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


@dataclass
class PipelineContext:
    page_id: str
    chapter_id: str
    project_id: str
    job_id: Optional[str]
    image_path: Path
    page_checksum: str
    width: int
    height: int
    source_language: str
    reading_direction: str
    force: bool = False
    preserve_manual: bool = True
    detection_provider_name: Optional[str] = None
    ocr_provider_name: Optional[str] = None

    # Intermediate artifacts across stages
    image: Optional[Image.Image] = None
    tiles: List[TileWindow] = field(default_factory=list)
    logical_bubbles: List[LogicalBubble] = field(default_factory=list)
    panels: List[PanelRegion] = field(default_factory=list)
    panel_split_fallback: bool = False
    panel_split_reason: Optional[str] = None
    panel_split_confidence: str = "fallback"  # 'strict' | 'relaxed' | 'fallback'
    stage_hashes: Dict[str, str] = field(default_factory=dict)
    stage_statuses: Dict[str, str] = field(default_factory=dict)
    detected_source_language: Optional[str] = None
    warnings: List[str] = field(default_factory=list)

    def close(self) -> None:
        if self.image is not None:
            try:
                self.image.close()
            except Exception:
                pass
            self.image = None

